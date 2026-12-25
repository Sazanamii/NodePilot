from typing import Any, Literal
from typing_extensions import NotRequired, TypedDict


class SetParametersOperation(TypedDict):
    op: Literal["set_parameters"]
    node_id: str
    values: dict[str, Any]


class Connect(TypedDict):
    op: Literal["connect"]
    node_id: str
    field: str
    source_id: str
    slot: int


class Disconnect(TypedDict):
    op: Literal["disconnect"]
    node_id: str
    field: str


class AddNode(TypedDict):
    op: Literal["add_node"]
    node_id: str
    class_type: str
    inputs: NotRequired[dict[str, Any]]
    pos: NotRequired[list[float]]


class RemoveNode(TypedDict):
    op: Literal["remove_node"]
    node_id: str


class SetSeeds(TypedDict):
    op: Literal["set_seeds"]
    seed: int | Literal["random"]
    scope: NotRequired[Literal["pending", "all"]]


Operation = SetSeeds | SetParametersOperation | Connect | Disconnect | AddNode | RemoveNode
