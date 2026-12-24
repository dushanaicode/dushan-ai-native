from framework.starter_ai.model.contract_dto import ContractDTO
from framework.starter_ai.model.match import Match
from framework.starter_ai.model.module_count import ModuleCount


class Search(ContractDTO):
    modules: tuple[ModuleCount, ...]
    matches: tuple[Match, ...]
