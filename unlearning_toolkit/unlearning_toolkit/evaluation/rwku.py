"""Explicit QA diagnostics for user-supplied RWKU evaluation splits."""

from ..data_sources import SourceConfig, build_source
from .tofu import TofuRoleEvaluator


class RwkuRoleEvaluator(TofuRoleEvaluator):
    benchmark = "rwku"

    def __init__(self, role, *, split=None, source=None, root=None, protocol="basic", **kwargs):
        if protocol != "basic":
            raise ValueError("RWKU currently supports the basic QA protocol only")
        if not source and not root:
            raise ValueError("RWKU evaluation requires an explicit source or root")
        super().__init__(role, split=split or role, source=source, root=root, protocol=protocol, **kwargs)

    def _load_split(self, split):
        return list(build_source(SourceConfig.from_mapping(self.source)).load_split(split))


class RwkuForgetEvaluator(RwkuRoleEvaluator):
    def __init__(self, **kwargs):
        super().__init__("forget", **kwargs)


class RwkuRetainEvaluator(RwkuRoleEvaluator):
    def __init__(self, **kwargs):
        super().__init__("retain", **kwargs)
