import argparse
import json
from pathlib import Path
from typing import Any

from app.api.contracts import DEFAULT_APPEARANCE
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
HEADER = (
    "// Generated from FastAPI OpenAPI. Run python -m app.export_contracts in backend/."
)


def type_name(schema: dict[str, Any], *, rust: bool) -> str:
    if "$ref" in schema:
        return str(schema["$ref"]).rsplit("/", 1)[-1]
    if "anyOf" in schema:
        variants = schema["anyOf"]
        if len(variants) == 2 and variants[1] == {"type": "null"}:
            inner = type_name(variants[0], rust=rust)
            return f"Option<{inner}>" if rust else f"{inner} | null"
        raise ValueError(f"Unsupported union: {schema}")
    if schema["type"] == "array":
        item = type_name(schema["items"], rust=rust)
        return f"Vec<{item}>" if rust else f"{item}[]"
    if "const" in schema and not rust:
        return json.dumps(schema["const"])
    if "enum" in schema and not rust:
        return " | ".join(json.dumps(value) for value in schema["enum"])
    primitives = {
        "string": ("string", "String"),
        "boolean": ("boolean", "bool"),
        "integer": ("number", "i64"),
    }
    return primitives[schema["type"]][int(rust)]


def render_types(schemas: dict[str, Any], *, rust: bool) -> str:
    blocks = [HEADER]
    if rust:
        blocks.extend(
            [
                "use serde::{Deserialize, Deserializer, Serialize};",
                """fn present<'de, D, T>(deserializer: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    T::deserialize(deserializer).map(Some)
}""",
            ]
        )
    for name, schema in sorted(schemas.items()):
        if "enum" in schema and schema["type"] == "string":
            if rust:
                body = [
                    f"    #[serde(rename = {json.dumps(value)})]\n    {value.title().replace('_', '')},"
                    for value in schema["enum"]
                ]
                blocks.append(
                    "#[derive(Debug, Deserialize, Serialize)]\n"
                    + f"pub(crate) enum {name} {{\n"
                    + "\n".join(body)
                    + "\n}"
                )
            else:
                values = [json.dumps(value) for value in schema["enum"]]
                declaration = f"export type {name} ="
                compact = f"{declaration} {' | '.join(values)};"
                expanded = "\n".join(f"  | {value}" for value in values)
                blocks.append(
                    compact if len(compact) <= 80 else f"{declaration}\n{expanded};"
                )
            continue
        if schema["type"] != "object":
            raise ValueError(f"Unsupported OpenAPI schema: {name}")
        fields = []
        mandatory = set(schema.get("required", []))
        for field, definition in schema["properties"].items():
            field_type = type_name(definition, rust=rust)
            if rust:
                if field not in mandatory and not field_type.startswith("Option<"):
                    fields.append(
                        '    #[serde(\n        default,\n        skip_serializing_if = "Option::is_none",'
                        '\n        deserialize_with = "present"\n    )]'
                    )
                    field_type = f"Option<{field_type}>"
                fields.append(f"    pub(crate) {field}: {field_type},")
            else:
                optional = "" if field in mandatory else "?"
                fields.append(f"  {field}{optional}: {field_type};")
        traits = "Deserialize, Serialize"
        if not any(
            field.get("format") == "password" for field in schema["properties"].values()
        ):
            traits = f"Debug, {traits}"
        declaration = (
            f"#[derive({traits})]\n#[serde(deny_unknown_fields)]\npub(crate) struct {name}"
            if rust
            else f"export interface {name}"
        )
        blocks.append(declaration + " {\n" + "\n".join(fields) + "\n}")
    if not rust:
        defaults = DEFAULT_APPEARANCE.model_dump(mode="json")
        defaults_text = "\n".join(
            f"  {key}: {json.dumps(value)}," for key, value in defaults.items()
        )
        blocks.append(
            f"export const defaultAppearance: Readonly<Appearance> = {{\n{defaults_text}\n}};"
        )
        ranges = [
            f"  {key}: [{field['minimum']}, {field['maximum']}],"
            for key, field in schemas["Appearance"]["properties"].items()
            if field.get("type") == "integer"
        ]
        blocks.append(
            "export const appearanceRanges = {\n" + "\n".join(ranges) + "\n} as const;"
        )
    return "\n\n".join(blocks) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export FastAPI contracts")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--schema", action="store_true")
    args = parser.parse_args()
    schema = create_app(
        token="a" * 64, port=49152, data_dir=Path.cwd(), app_version="0.0.0"
    ).openapi()
    if args.schema:
        print(json.dumps(schema, indent=2))
        return 0

    schemas = schema["components"]["schemas"]
    stale = False
    for relative, rust in [
        ("frontend/src/api/contracts.ts", False),
        ("frontend/src-tauri/src/backend/contracts.rs", True),
    ]:
        path = ROOT / relative
        content = render_types(schemas, rust=rust)
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                print(f"Stale OpenAPI contracts: {relative}")
                stale = True
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
    return int(stale)


if __name__ == "__main__":
    raise SystemExit(main())
