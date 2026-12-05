import csv
import hashlib
import json
import os
import tempfile
import uuid
from dataclasses import dataclass
from dataclasses import field
from enum import Enum
from io import StringIO
from pathlib import Path
from types import MappingProxyType
from typing import Any
from typing import Dict
from typing import List
from typing import Mapping
from typing import Optional
from typing import Union

from typing_extensions import override

from geophires_x.ParameterUtils import COMMENT_PARAMETER_NAME_PREFIX


class EndUseOption(Enum):
    """
    TODO consolidate with geophires_x.OptionList.EndUseOptions
    """

    ELECTRICITY = 1
    DIRECT_USE_HEAT = 2
    COGEN_TOPPING_CYCLE = 3
    COGEN_BOTTOMING_CYCLE = 4
    COGEN_SPLIT_OF_MASS_FLOW_RATE = 5
    COGENERATION_TOPPING_EXTRA_HEAT = 31
    COGENERATION_TOPPING_EXTRA_ELECTRICTY = 32
    COGENERATION_BOTTOMING_EXTRA_ELECTRICTY = 41
    COGENERATION_BOTTOMING_EXTRA_HEAT = 42
    COGENERATION_PARALLEL_EXTRA_HEAT = 51
    COGENERATION_PARALLEL_EXTRA_ELECTRICTY = 52
    ABSORPTION_CHILLER = 6
    HEAT_PUMP = 7
    DISTRICT_HEATING = 8


class PowerPlantType(Enum):
    SUBCRITICAL_ORC = 1
    SUPERCRITICAL_ORC = 2
    SINGLE_FLASH = 3
    DOUBLE_FLASH = 4


class GeophiresInputParameters:
    """
    .. deprecated:: v3.9.21
        Use :class:`~geophires_x_client.geophires_input_parameters.ImmutableGeophiresInputParameters` instead for
        better performance and guardrails against erroneous usage.
        This class is kept for backwards compatibility, but does not work with GeophiresXClient caching and is more
        susceptible to potential bugs due to its mutability.
    """

    def __init__(self, params: Optional[MappingProxyType] = None, from_file_path: Optional[Path] = None):
        """
        Note that params will override any duplicate entries in from_file_path
        """

        assert (params is not None) or (from_file_path is not None), 'One of params or from_file_path must be provided'

        if params is not None:
            self._params = dict(params)
            self._file_path = Path(tempfile.gettempdir(), f'geophires-input-params_{uuid.uuid4()!s}.txt')

            if from_file_path is not None:
                # Note: This has a potential race condition if the file doesn't exist at the time of 'a',
                with open(from_file_path, encoding='UTF-8') as base_file:
                    with open(self._file_path, 'a', encoding='UTF-8') as f:
                        f.writelines(base_file.readlines())
        else:
            self._file_path = from_file_path

        if params is not None:
            # TODO validate params - i.e. that all names are accepted by simulation, values don't exceed max allowed,
            #  etc.

            with open(self._file_path, 'a', encoding='UTF-8') as f:
                f.writelines([', '.join([str(p) for p in param_item]) + '\n' for param_item in self._params.items()])

        self._id = hash(self._file_path)

    def as_file_path(self):
        return self._file_path

    def get_output_file_path(self):
        return Path(tempfile.gettempdir(), f'geophires-result_{self._id}.out')

    def as_text(self):
        with open(self.as_file_path(), encoding='UTF-8') as f:
            return f.read()

    def __hash__(self):
        """
        Note hashes for equivalent parameters may not be equal.
        Use ImmutableGeophiresInputParameters instead.
        """

        return self._id


@dataclass(frozen=True)
class ImmutableGeophiresInputParameters(GeophiresInputParameters):
    """
    An immutable, self-contained, and content-hashable set of GEOPHIRES
    input parameters.

    This class is hashable based on its logical content, making it safe for
    caching. It generates its file representation on-demand and is designed
    for use cases where parameter sets must be treated as immutable values.
    """

    params: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    from_file_path: Union[Path, str, None] = None

    # A unique ID for this instance, used for file I/O but not for hashing or equality.
    _instance_id: uuid.UUID = field(default_factory=uuid.uuid4, init=False, repr=False, compare=False)

    def __post_init__(self):
        """
        Validates input and normalizes field types for immutability and consistency.
        - Ensures from_file_path is a Path object if provided as a string.
        - Ensures the params dictionary is an immutable mapping proxy.
        """
        # Normalize from_file_path to a Path object. object.__setattr__ is required
        # because the dataclass is frozen.
        if self.from_file_path and isinstance(self.from_file_path, str):
            object.__setattr__(self, 'from_file_path', Path(self.from_file_path))

        # Ensure params is an immutable proxy
        if not isinstance(self.params, MappingProxyType):
            object.__setattr__(self, 'params', MappingProxyType(self.params))

    def cache_key(self) -> tuple:
        """Return a content key that can be compared across Python processes."""
        base_file = self.from_file_path
        if self.from_file_path and self.from_file_path.exists():
            base_file = hashlib.sha256(self.from_file_path.read_bytes()).digest()
        return frozenset(self.params.items()), base_file

    @override
    def __hash__(self) -> int:
        return hash(self.cache_key())

    def __deepcopy__(self, memo):
        """
        Return the instance itself for deepcopy, as the object is immutable.

        This implementation prevents a TypeError when `copy.deepcopy` is used
        on an object containing an instance of this class, as it avoids trying
        to pickle the internal `mappingproxy` object.

        Args:
            memo: The memoization dictionary used by `copy.deepcopy` to prevent
                  infinite recursion in case of circular references.
        """
        # Add self to the memoization dictionary to handle circular references correctly.
        memo[id(self)] = self
        return self

    def __getstate__(self) -> dict:
        """
        Prepare the object's state for pickling.
        Converts the mappingproxy to a regular dict, which is pickleable.
        """
        state = self.__dict__.copy()
        # Convert mappingproxy to dict for serialization
        state['params'] = dict(self.params)
        return state

    def __setstate__(self, state: dict):
        """
        Restore the object's state after unpickling.
        Converts the dict back to a mappingproxy to maintain immutability.
        """
        # Convert dict back to mappingproxy
        state['params'] = MappingProxyType(state['params'])
        # Restore the instance's dictionary
        self.__dict__.update(state)

    @override
    def as_file_path(self) -> Path:
        """
        Creates a temporary file representation of the parameters on demand.
        The resulting file path is cached on the instance for efficiency.
        """
        # Use hasattr to check for the cached attribute on the frozen instance
        if hasattr(self, '_cached_file_path'):
            return self._cached_file_path

        file_path = Path(tempfile.gettempdir(), f'geophires-input-params_{self._instance_id!s}.txt')

        with open(file_path, 'w+', encoding='UTF-8') as f:
            if self.from_file_path:
                with open(self.from_file_path, encoding='UTF-8') as base_file:
                    f.write(base_file.read())

            if self.params:
                # Ensure there is a newline between the base file content and appended params.
                if self.from_file_path and f.tell() > 0:
                    f.seek(f.tell() - 1)
                    if f.read(1) != '\n':
                        f.write('\n')
                f.writelines([f'{key}, {value}\n' for key, value in self.params.items()])

        # Cache the path on the instance after creation.
        object.__setattr__(self, '_cached_file_path', file_path)
        return file_path

    @override
    def get_output_file_path(self) -> Path:
        """Returns a unique path for the GEOPHIRES output file."""
        return Path(tempfile.gettempdir(), f'geophires-result_{self._instance_id!s}.out')

    def as_csv(self, parse_units_and_comments: bool = False) -> str:
        """
        This method returns the input parameters in CSV (Comma-Separated Values) format, using its
        internal dictionary as the definitive source.  It does not include a header, but uses the
        same columns as GeophiresXResult.as_csv, and is meant to be used in conjunction with the same.
        """

        if self.from_file_path:
            raise NotImplementedError('CSV from file path is not implemented.')

        if parse_units_and_comments:

            def _get_file_path(file_name: Union[str, Path]) -> str:
                return os.path.join(os.path.abspath(os.path.dirname(__file__)), str(file_name))

            with open(_get_file_path('../geophires_x_schema_generator/geophires-request.json'), encoding='utf-8') as f:
                request_schema: Dict[str, Any] = json.loads(f.read())

        f = StringIO()
        w = csv.writer(f)

        def _row_entries(param_name: str, param_value_raw: str) -> List[str]:
            value_entry = (str(param_value_raw) if param_value_raw is not None else '').strip()
            units_entry = ''
            comment_entry = ''

            if param_name.startswith(COMMENT_PARAMETER_NAME_PREFIX):
                comment_entry = param_value_raw
                value_entry = ''
            elif parse_units_and_comments:
                # TODO consolidate with other codebase parameter parsing logic...

                param_schema = request_schema['properties'].get(param_name, {param_name: {}})
                is_array_type = param_schema.get('type') == 'array'

                value_non_value_split = (
                    value_entry.split(' ', maxsplit=1) if not is_array_type else value_entry.split(', --', maxsplit=1)
                )
                value_entry = value_non_value_split[0].rstrip(',').rstrip()
                remainder = value_non_value_split[1] if len(value_non_value_split) > 1 else ''

                default_units_for_param = param_schema.get('units', '')

                if is_array_type:
                    # For array-type params, the ', --' split already consumed the comment delimiter;
                    # whatever remains is the comment (no units possible from the value string).
                    comment_entry = remainder.lstrip() if remainder else ''
                    units_entry = default_units_for_param
                else:
                    # For scalar params, remainder is either "<units>" or "-- <comment>"
                    # (optionally "<units> -- <comment>").
                    unit_and_comment_split = remainder.split(' --', maxsplit=1) if remainder else ['']
                    units_part = unit_and_comment_split[0]
                    if units_part.lstrip().startswith('--'):
                        # No units, just an inline comment introduced by '-- '.
                        comment_entry = units_part.lstrip()[2:].lstrip()
                        units_entry = default_units_for_param
                    else:
                        units_entry = units_part if units_part != '' else default_units_for_param
                        if len(unit_and_comment_split) > 1:
                            comment_entry = unit_and_comment_split[1].lstrip()

            return [
                'INPUT PARAMETERS',
                param_name,
                '',  # Year column, N/A for input parameters
                value_entry,
                units_entry,
                comment_entry,
            ]

        w.writerows([_row_entries(key, value) for key, value in self.params.items()])
        return f.getvalue()
