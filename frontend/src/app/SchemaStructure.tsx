import { useId, useRef, useState } from "react";
import type {
  CatalogScopeUpdate,
  CatalogSelection,
  CatalogSnapshot,
  Locale,
  RelationMetadata,
} from "../api/contracts";
import { Icon } from "../components/Icon";
import { Button, Card } from "../components/ui";
import type { SchemaLabels } from "./schema-labels";

type Selection = Map<string, Set<string>>;

function toSelection(items: CatalogSelection[]): Selection {
  return new Map(
    items.map(({ relation, columns }) => [relation, new Set(columns)]),
  );
}

function selectedColumns(selection: Selection) {
  return [...selection.values()].reduce(
    (count, columns) => count + columns.size,
    0,
  );
}

function sameSelection(selection: Selection, saved: CatalogSelection[]) {
  return (
    selection.size === saved.length &&
    saved.every(({ relation, columns }) => {
      const current = selection.get(relation);
      return (
        current?.size === columns.length &&
        columns.every((column) => current.has(column))
      );
    })
  );
}

function Names({ names }: { names: string[] }) {
  return (
    <span className="schema-names">
      <bdi>{names.join(", ")}</bdi>
    </span>
  );
}

function RelationKeys({
  relation,
  text,
  follow,
}: {
  relation: RelationMetadata;
  text: SchemaLabels;
  follow: (name: string) => void;
}) {
  const { primary_key, unique_keys, foreign_keys, indexes } = relation;
  return (
    <>
      {primary_key && (
        <div className="schema-primary">
          <strong>{text.primary}</strong>
          <Names names={primary_key.columns} />
        </div>
      )}
      {foreign_keys.length > 0 && (
        <details className="schema-disclosure" open>
          <summary>
            {text.foreign} <span>{foreign_keys.length}</span>
          </summary>
          <ul>
            {foreign_keys.map((key, index) => (
              <li key={key.name ?? index}>
                <Names names={key.columns} />
                <Icon name="right" />
                <Button variant="quiet" onClick={() => follow(key.target)}>
                  <bdi>{key.target}</bdi>
                </Button>
                <Names names={key.target_columns} />
              </li>
            ))}
          </ul>
        </details>
      )}
      {indexes.length > 0 && (
        <details className="schema-disclosure">
          <summary>
            {text.indexes} <span>{indexes.length}</span>
          </summary>
          <ul>
            {indexes.map((index, indexNumber) => (
              <li key={index.name ?? indexNumber}>
                {index.name && <bdi>{index.name}</bdi>}
                <Names names={index.columns} />
                {(index.unique || index.partial || index.expression) && (
                  <span className="schema-muted">
                    {[
                      index.unique && text.unique,
                      index.partial && text.filtered,
                      index.expression && text.expression,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
      {unique_keys.length > 0 && (
        <details className="schema-disclosure">
          <summary>
            {text.unique} <span>{unique_keys.length}</span>
          </summary>
          <ul>
            {unique_keys.map((key, index) => (
              <li key={key.name ?? index}>
                {key.name && <bdi>{key.name}</bdi>}
                <Names names={key.columns} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

export function SchemaStructure({
  snapshot,
  locale,
  text,
  saving,
  save,
}: {
  snapshot: CatalogSnapshot;
  locale: Locale;
  text: SchemaLabels;
  saving: boolean;
  save: (value: CatalogScopeUpdate) => void;
}) {
  const title = useId();
  const [filter, setFilter] = useState("");
  const [active, setActive] = useState("");
  const [draft, setDraft] = useState<{
    revision: string;
    selection: Selection;
  }>();
  const selection =
    draft?.revision === snapshot.scope_revision
      ? draft.selection
      : toSelection(snapshot.selection);
  const relationHeading = useRef<HTMLHeadingElement>(null);
  const needle = filter.trim().toLocaleLowerCase(locale);
  const matches = (name: string) =>
    name.toLocaleLowerCase(locale).includes(needle);
  const visible = snapshot.metadata.relations.filter(
    ({ name, columns }) =>
      matches(name) || columns.some((column) => matches(column.name)),
  );
  const relation = visible.find(({ name }) => name === active) ?? visible[0];
  const allowed = relation ? selection.get(relation.name) : undefined;
  const editable = !snapshot.metadata.partial;

  function choose(relationName: string, columns: Set<string>) {
    const updated = new Map(selection);
    if (columns.size > 0) updated.set(relationName, columns);
    else updated.delete(relationName);
    setDraft({ revision: snapshot.scope_revision, selection: updated });
  }

  function toggleColumn(relationName: string, name: string, checked: boolean) {
    const updated = new Set(allowed);
    if (checked) updated.add(name);
    else updated.delete(name);
    choose(relationName, updated);
  }

  function follow(name: string) {
    setFilter("");
    setActive(name);
    requestAnimationFrame(() => relationHeading.current?.focus());
  }

  return (
    <div className="schema-grid">
      <Card glass className="schema-objects" aria-labelledby={title}>
        <div className="schema-section-heading">
          <h2 id={title}>{text.objects}</h2>
          <span>{visible.length}</span>
        </div>
        <label className="catalog-search">
          <Icon name="search" />
          <input
            type="search"
            aria-label={text.search}
            placeholder={text.search}
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          />
        </label>
        {visible.length === 0 && (
          <p className="schema-muted" role="status">
            {needle ? text.noMatches : text.noRelations}
          </p>
        )}
        <ul className="schema-object-list">
          {visible.map((object) => (
            <li key={object.name}>
              <button
                type="button"
                className="schema-object"
                aria-current={relation?.name === object.name || undefined}
                onClick={() => setActive(object.name)}
              >
                <Icon name={object.kind === "view" ? "file" : "database"} />
                <span>
                  <bdi>{object.name}</bdi>
                  <small>{text[object.kind]}</small>
                </span>
                <Icon name="right" />
              </button>
            </li>
          ))}
        </ul>
      </Card>
      {relation && (
        <Card className="schema-object-detail">
          <header className="schema-section-heading">
            <div>
              <div className="schema-breadcrumb">
                <bdi>{snapshot.metadata.schema_name}</bdi>
                <Icon name="right" />
                <span>{text[relation.kind]}</span>
              </div>
              <h2 ref={relationHeading} tabIndex={-1}>
                <bdi>{relation.name}</bdi>
              </h2>
            </div>
            <span>
              {relation.columns.length} · {text.columns}
            </span>
          </header>
          {relation.comment && (
            <p className="schema-muted">
              <bdi>{relation.comment}</bdi>
            </p>
          )}
          <RelationKeys relation={relation} text={text} follow={follow} />
          <div className="schema-column-scroll">
            <table className="schema-columns" aria-label={text.columns}>
              <thead>
                <tr>
                  {editable && (
                    <th scope="col">
                      <input
                        type="checkbox"
                        aria-label={text.allowAll}
                        disabled={saving}
                        ref={(input) => {
                          if (input)
                            input.indeterminate = Boolean(
                              allowed?.size &&
                                allowed.size < relation.columns.length,
                            );
                        }}
                        checked={Boolean(
                          relation.columns.length &&
                            allowed?.size === relation.columns.length,
                        )}
                        onChange={(event) =>
                          choose(
                            relation.name,
                            new Set(
                              event.target.checked
                                ? relation.columns.map(({ name }) => name)
                                : [],
                            ),
                          )
                        }
                      />
                    </th>
                  )}
                  <th scope="col">{text.name}</th>
                  <th scope="col">{text.type}</th>
                  <th scope="col">{text.nullable}</th>
                </tr>
              </thead>
              <tbody>
                {relation.columns.map((column) => (
                  <tr
                    key={column.name}
                    data-match={Boolean(needle) && matches(column.name)}
                  >
                    {editable && (
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`${text.allow} · ${column.name}`}
                          disabled={saving}
                          checked={allowed?.has(column.name) ?? false}
                          onChange={(event) =>
                            toggleColumn(
                              relation.name,
                              column.name,
                              event.target.checked,
                            )
                          }
                        />
                      </td>
                    )}
                    <th scope="row">
                      <bdi>{column.name}</bdi>
                      {column.comment && (
                        <small>
                          <bdi>{column.comment}</bdi>
                        </small>
                      )}
                    </th>
                    <td>
                      <bdi>{column.data_type || text.untyped}</bdi>
                    </td>
                    <td>{column.nullable ? text.yes : text.no}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {editable && (
            <footer className="schema-scope">
              <div>
                <h3>{text.scope}</h3>
                <p>{text.scopeHint}</p>
                <span aria-live="polite">
                  {text.chosen} · {selectedColumns(selection)}
                </span>
              </div>
              <Button
                busy={saving}
                disabled={sameSelection(selection, snapshot.selection)}
                onClick={() =>
                  save({
                    version: snapshot.version,
                    scope_revision: snapshot.scope_revision,
                    selection: [...selection].map(([relation, columns]) => ({
                      relation,
                      columns: [...columns],
                    })),
                  })
                }
              >
                {text.saveScope}
              </Button>
            </footer>
          )}
        </Card>
      )}
    </div>
  );
}
