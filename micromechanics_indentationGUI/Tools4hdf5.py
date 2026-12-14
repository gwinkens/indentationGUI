""" Module for tools for hdf5

All hdf5-files written by the GUI follow the NeXus format (https://www.nexusformat.org):
groups carry the attribute NX_class, numeric fields carry the attribute units.
"""
from pathlib import Path

import h5py
import pandas as pd

from . import __version__
from .nexus_common import ENTRY_NAMES, nexus_entry, nexus_field, nexus_group, nexus_name, nexus_process, \
  program_version
from .nexus_common import nexus_file as _nexus_file

NEXUS_CREATOR = 'micromechanics_indentationGUI'
CONVERSION_PROGRAM = 'convertXLSXtoHDF5'

def _normalize_excel_sheet_for_hdf5(data):
  """Convert Excel sheet columns to HDF5-friendly NumPy/object dtypes."""
  if data.empty and len(data.columns) == 0:
    return data
  normalized_columns = []
  for i, col_name in enumerate(data.columns):
    column = data.iloc[:, i]
    if i == 0 and col_name == 'Markers':
      column = column.map(lambda value: '' if pd.isna(value) else str(value)).astype(object)
    else:
      column = pd.Series(
        pd.to_numeric(column, errors='coerce').to_numpy(dtype='float64'),
        index=data.index,
      )
    normalized_columns.append(column)
  normalized_data = pd.DataFrame(
    {i: column.to_numpy() for i, column in enumerate(normalized_columns)},
    index=data.index,
  )
  normalized_data.columns = data.columns
  return normalized_data

def nexus_file(fileName):
  """
  Create a new NeXus file of this program; the caller has to close it

  Args:
    fileName (str): full file path

  Returns:
    h5py.File: opened file, root group is NXroot
  """
  return _nexus_file(fileName, NEXUS_CREATOR, program_version(__file__, __version__))

def convertXLSXtoHDF5(XLSX_File,progressbar=None):
  """
  convert xlsx-file to NeXus hdf5-file with the same name and suffix .h5

  Each sheet becomes a NXcollection in /entry (attribute sheet_name: original name),
  each column a field in it (attribute long_name: original column name).

  Args:
    XLSX_File (string): the full file path of the xlsx-file
    progressbar (def) : to describe the percent of progress
  """
  df = pd.ExcelFile(XLSX_File)
  with nexus_file(str(Path(XLSX_File).with_suffix('.h5'))) as hdf:
    entry = nexus_entry(hdf, f'Raw data of {Path(XLSX_File).name}')
    conversion = nexus_process(entry, 'conversion', CONVERSION_PROGRAM)
    parameters = nexus_group(conversion, 'parameters', 'NXparameters')
    nexus_field(parameters, 'source_file', str(XLSX_File))
    usedSheetNames = ENTRY_NAMES | {'conversion'}
    for idx, sheet_name in enumerate(df.sheet_names):
      data = _normalize_excel_sheet_for_hdf5(df.parse(sheet_name))
      sheet = nexus_group(entry, nexus_name(sheet_name, usedSheetNames), 'NXcollection', sheet_name=sheet_name)
      usedColumnNames = set()
      for i, col_name in enumerate(data.columns):
        nexus_field(sheet, nexus_name(col_name, usedColumnNames), data.iloc[:, i].to_numpy(), long_name=str(col_name))
      if progressbar is not None:
        progressbar(idx/len(df.sheet_names)*100, 'convert')

class ConvertedXLSX:
  """
  Read a xlsx-file converted by convertXLSXtoHDF5

  Offers the methods of pandas.HDFStore that are used for reading: keys, get, close
  """
  def __init__(self, fileName):
    """
    Args:
      fileName (str): full path of the .h5 file

    Raises:
      OSError: if the file cannot be opened
      ValueError: if the file was not written by convertXLSXtoHDF5 (e.g. old pandas format)
    """
    self.hdf = h5py.File(fileName, mode='r')
    try:
      program = self.hdf['entry/conversion/program'].asstr()[()]
    except (KeyError, TypeError):
      program = None
    if self.hdf.attrs.get('creator') != NEXUS_CREATOR or program != CONVERSION_PROGRAM:
      self.hdf.close()
      raise ValueError(f'{fileName} is not a converted xlsx-file')
    self.sheets = {group.attrs['sheet_name']: group for group in self.hdf['entry'].values()
                   if isinstance(group, h5py.Group) and 'sheet_name' in group.attrs}

  def keys(self):
    """
    Returns:
      list: sheet names with leading '/' like pandas.HDFStore
    """
    return [f'/{sheet_name}' for sheet_name in self.sheets]

  def get(self, key):
    """
    Args:
      key (str): sheet name, with or without leading '/'

    Returns:
      DataFrame: content of the sheet
    """
    sheet = self.sheets[key[1:] if key.startswith('/') else key]
    columns = {}
    for field in sheet.values():
      if h5py.check_string_dtype(field.dtype) is not None:
        columns[field.attrs['long_name']] = field.asstr()[()].astype(object)
      else:
        columns[field.attrs['long_name']] = field[()]
    return pd.DataFrame(columns)

  def close(self):
    """close the file"""
    self.hdf.close()
