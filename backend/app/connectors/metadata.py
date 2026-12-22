from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

MetadataName = Annotated[str, StringConstraints(min_length=1, max_length=256)]
MAX_OBJECTS = 64
MAX_FIELDS = 128
MAX_METADATA_BYTES = 512 * 1024


class MetadataModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RelationKind(StrEnum):
    TABLE = "table"
    VIEW = "view"


class RelationDependency(StrEnum):
    STANDALONE = "standalone"
    INDIRECT = "indirect"
    UNKNOWN = "unknown"


class ColumnOrigin(StrEnum):
    STORED = "stored"
    COMPUTED = "computed"
    UNKNOWN = "unknown"


class ColumnMetadata(MetadataModel):
    name: MetadataName
    data_type: str
    nullable: bool
    comment: str | None
    origin: ColumnOrigin = ColumnOrigin.UNKNOWN


class KeyMetadata(MetadataModel):
    name: MetadataName | None
    columns: tuple[MetadataName, ...]


class ForeignKeyMetadata(KeyMetadata):
    target: MetadataName
    target_columns: tuple[MetadataName, ...]


class IndexMetadata(KeyMetadata):
    unique: bool
    partial: bool
    expression: bool


class RelationMetadata(MetadataModel):
    name: MetadataName
    kind: RelationKind
    comment: str | None
    columns: tuple[ColumnMetadata, ...]
    primary_key: KeyMetadata | None
    unique_keys: tuple[KeyMetadata, ...]
    foreign_keys: tuple[ForeignKeyMetadata, ...]
    indexes: tuple[IndexMetadata, ...]
    dependency: RelationDependency = RelationDependency.UNKNOWN


class SchemaMetadata(MetadataModel):
    database: MetadataName
    schemas: tuple[MetadataName, ...]
    schema_name: MetadataName | None
    relations: tuple[RelationMetadata, ...]
    partial: bool


def visible_relationships(metadata: SchemaMetadata) -> SchemaMetadata:
    relations = []
    budget = MAX_METADATA_BYTES - 96 * 1024
    for relation in metadata.relations:
        budget -= len(relation.model_dump_json().encode("utf-8")) + 1
        if budget < 0:
            break
        relations.append(relation)
    columns = {
        relation.name: {column.name for column in relation.columns}
        for relation in relations
    }
    primary = {
        relation.name: relation.primary_key.columns
        for relation in relations
        if relation.primary_key is not None
    }

    def target_columns(key: ForeignKeyMetadata) -> tuple[str, ...]:
        return key.target_columns or primary.get(key.target, ())

    return SchemaMetadata(
        database=metadata.database,
        schemas=metadata.schemas,
        schema_name=metadata.schema_name,
        partial=metadata.partial or len(relations) != len(metadata.relations),
        relations=tuple(
            relation.model_copy(
                update={
                    "foreign_keys": tuple(
                        key.model_copy(update={"target_columns": target_columns(key)})
                        for key in relation.foreign_keys
                        if key.target in columns
                        and len(target_columns(key)) == len(key.columns)
                        and set(target_columns(key)) <= columns[key.target]
                    ),
                }
            )
            for relation in relations
        ),
    )
