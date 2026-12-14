"""Common NeXus helpers (hdf5, https://www.nexusformat.org)

Shared by TEM_orientation_identifier, PTP_analysis_made_simple and micromechanics-indentationGUI, so that all
their files have the same skeleton. The copies in the three repositories are identical: change one, copy it to
the others and increase NEXUS_COMMON_VERSION.

Skeleton of every file:
  /                   NXroot      @default=entry, @file_name, @file_time, @creator, @creator_version
    /entry            NXentry     title, start_time, program_name (@version)
      /user           NXuser      name, affiliation, ORCID, email: from USER_FILE, else the name from git
      /sample         NXsample    name, if a sample name is given
      /<process>      NXprocess   program, version, date; with nexus_process()

USER_FILE (JSON), e.g.
  {"name": "Firstname Lastname", "affiliation": "Institute", "ORCID": "https://orcid.org/0000-0000-0000-0000",
   "email": "name@example.org"}
"""
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

NEXUS_COMMON_VERSION = '1.0.0'
USER_FILE = Path.home()/'.config'/'nexus_user.json'
USER_KEYS = ('name', 'affiliation', 'ORCID', 'email')                    # fields of NXuser, in this order
ENTRY_NAMES = {'title', 'start_time', 'program_name', 'user', 'sample'} # names used by nexus_entry


def _git(folder, *args):
  """ Output of a git command in folder, None if git fails """
  try:
    return subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True, timeout=5,
                          check=True).stdout.strip()
  except (OSError, subprocess.SubprocessError):
    return None


def program_version(module_file, version=None):
  """
  Version of a program, with the git commit if it runs from a git repository

  Args:
    module_file (str): __file__ of a module of the program; the commit is only added if git tracks this file
    version (str): version of the program, e.g. __version__

  Returns:
    str: e.g. '1.0.0 (git 74d2ab4-dirty)'; '-dirty' marks uncommitted changes; 'unknown' if nothing is known
  """
  path = Path(module_file).resolve()
  commit = None
  if _git(path.parent, 'ls-files', '--error-unmatch', path.name) is not None:  # not: installed in a venv of a repo
    commit = _git(path.parent, 'describe', '--always', '--dirty')
  if version and commit:
    return f'{version} (git {commit})'
  return version or commit or 'unknown'


def read_user():
  """
  Person who creates the file

  Returns:
    dict: keys of USER_KEYS with values; from USER_FILE, else the user name of git; empty if nothing is known
  """
  try:
    data = json.loads(USER_FILE.read_text(encoding='utf-8'))
    user = {key: str(data[key]).strip() for key in USER_KEYS if str(data.get(key, '')).strip()}
  except (OSError, ValueError, AttributeError):
    user = {}
  if 'name' not in user:
    name = _git(Path.cwd(), 'config', 'user.name')
    if name:
      user['name'] = name
  return user


def nexus_name(label, used_names=None):
  """
  Convert a label (e.g. sheet or column name) into a NeXus conform name [a-zA-Z0-9_]

  Args:
    label (str): original label
    used_names (set): names already used in the same group; the returned name is added

  Returns:
    str: name, unique within used_names
  """
  name = re.sub(r'[^0-9a-zA-Z_]+', '_', str(label)).strip('_') or 'unnamed'
  if used_names is None:
    return name
  unique_name, counter = name, 2
  while unique_name in used_names:
    unique_name = f'{name}_{counter}'
    counter += 1
  used_names.add(unique_name)
  return unique_name


def nexus_group(parent, name, nx_class, **attrs):
  """
  Create a NeXus group

  Args:
    parent (h5py.Group): parent group
    name (str): name of the group
    nx_class (str): NeXus base class, e.g. NXentry
    attrs: further attributes

  Returns:
    h5py.Group: the new group
  """
  group = parent.create_group(name, track_order=True)
  group.attrs['NX_class'] = nx_class
  group.attrs.update(attrs)
  return group


def nexus_field(group, name, values, units=None, long_name=None):
  """
  Write a NeXus field (dataset)

  Args:
    group (h5py.Group): parent group
    name (str): name of the field
    values (any): scalar, string, list or array; None in numeric lists is stored as NaN
    units (str): units of numeric values
    long_name (str): human readable name

  Returns:
    h5py.Dataset: the new field
  """
  if isinstance(values, str):
    dataset = group.create_dataset(name, data=values, dtype=h5py.string_dtype())
  else:
    array = np.asarray(values)
    if array.dtype.kind == 'O' and not any(isinstance(value, str) for value in array.ravel()):
      #numbers mixed with None
      try:
        array = np.array([np.nan if value is None else value for value in array.ravel()],
                         dtype=np.float64).reshape(array.shape)
      except (TypeError, ValueError):
        pass
    if array.dtype.kind in 'OUS':
      #fixed length utf-8 strings: unlike variable length strings they can be compressed
      encoded = [('' if value is None else str(value)).encode('utf-8') for value in array.ravel()]
      length = max([1]+[len(value) for value in encoded])
      array = np.array(encoded, dtype=h5py.string_dtype('utf-8', length)).reshape(array.shape)
      dataset = group.create_dataset(name, data=array,
                                     **({'compression':'gzip', 'compression_opts':9} if array.size > 0 else {}))
    elif array.ndim > 0 and array.size > 0:
      dataset = group.create_dataset(name, data=array, compression='gzip', compression_opts=9, shuffle=True)
    else:
      dataset = group.create_dataset(name, data=array)
  if units is not None:
    dataset.attrs['units'] = units
  if long_name is not None:
    dataset.attrs['long_name'] = long_name
  return dataset


def nexus_file(file_name, creator, version):
  """
  Create a new NeXus file; the caller has to close it

  Args:
    file_name (str): full file path
    creator (str): name of the program
    version (str): version of the program, see program_version

  Returns:
    h5py.File: opened file, root group is NXroot with default entry
  """
  hdf = h5py.File(file_name, mode='w', track_order=True)
  hdf.attrs.update(NX_class='NXroot', default='entry', file_name=Path(file_name).name,
                   file_time=datetime.now().astimezone().isoformat(timespec='seconds'),
                   creator=creator, creator_version=version,
                   HDF5_Version=h5py.version.hdf5_version, h5py_version=h5py.version.version)
  return hdf


def nexus_entry(hdf, title, sample=None, start_time=None, **attrs):
  """
  Create /entry with title, start_time, program_name, user and sample

  Args:
    hdf (h5py.File): file created with nexus_file
    title (str): title of the entry
    sample (str): name of the sample, e.g. as in PASTA-ELN; no NXsample if empty
    start_time (str): ISO 8601 time of the measurement or analysis; default: the time of the file
    attrs: further attributes of the entry, e.g. default='results'

  Returns:
    h5py.Group: the entry; its names in use are ENTRY_NAMES
  """
  entry = nexus_group(hdf, 'entry', 'NXentry', **attrs)
  nexus_field(entry, 'title', str(title))
  nexus_field(entry, 'start_time', start_time or hdf.attrs['file_time'])
  nexus_field(entry, 'program_name', hdf.attrs['creator']).attrs['version'] = hdf.attrs['creator_version']
  if user := read_user():
    group = nexus_group(entry, 'user', 'NXuser')
    for key in USER_KEYS:
      if key in user:
        nexus_field(group, key, user[key])
  if sample is not None and str(sample).strip():
    nexus_field(nexus_group(entry, 'sample', 'NXsample'), 'name', str(sample).strip())
  return entry


def nexus_process(entry, name, program, date=None):
  """
  Create a NXprocess with program, version and date (provenance)

  Args:
    entry (h5py.Group): entry created with nexus_entry
    name (str): name of the group, e.g. analysis
    program (str): name of the calculation
    date (str): ISO 8601 time; default: the time of the file

  Returns:
    h5py.Group: the process; add NXparameters to it
  """
  hdf = entry.file
  process = nexus_group(entry, name, 'NXprocess')
  nexus_field(process, 'program', program)
  nexus_field(process, 'version', hdf.attrs['creator_version'])
  nexus_field(process, 'date', date or hdf.attrs['file_time'])
  return process
