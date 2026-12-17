"use client";

import { useState } from "react";
import { resolveSchemaRef, schemaFieldTitle, scaffoldSchemaValue, type JsonSchema } from "@/lib/agent-config";
import { orchestrationFieldElementId } from "./sections";

const field =
  "w-full rounded-lg border border-hairline bg-surface-card px-3 py-2 text-sm text-ink focus:border-primary focus:outline-none";

export function setAtPath(root: unknown, path: (string | number)[], value: unknown): unknown {
  if (path.length === 0) return value;
  const [head, ...tail] = path;
  if (Array.isArray(root)) {
    const next = [...root];
    next[Number(head)] = setAtPath(next[Number(head)], tail, value);
    return next;
  }
  const next = { ...(root as Record<string, unknown>) };
  next[String(head)] = setAtPath(next[String(head)], tail, value);
  return next;
}

function JsonValueField({
  label,
  value,
  onCommit,
}: {
  label: string;
  value: unknown;
  onCommit: (next: unknown) => void;
}) {
  const externalJson = JSON.stringify(value);
  const [local, setLocal] = useState(() => ({
    source: externalJson,
    text: JSON.stringify(value, null, 2),
    error: "",
  }));
  const current = local.source === externalJson
    ? local
    : { source: externalJson, text: JSON.stringify(value, null, 2), error: "" };

  return (
    <label className="block space-y-1 text-sm font-medium text-ink">
      <span>{label}</span>
      <textarea
        rows={6}
        className={`${field} min-h-28 font-mono text-xs resize-y`}
        value={current.text}
        onChange={(event) => {
          const text = event.target.value;
          try {
            const parsed = JSON.parse(text) as unknown;
            setLocal({ source: JSON.stringify(parsed), text, error: "" });
            onCommit(parsed);
          } catch {
            setLocal({ source: externalJson, text, error: "Enter valid JSON to apply changes." });
          }
        }}
      />
      {current.error && <span className="block text-xs font-normal text-error">{current.error}</span>}
    </label>
  );
}

function StringBooleanField({
  label,
  description,
  value,
  onChange,
}: {
  label: string;
  description?: string;
  value: unknown;
  onChange: (next: string | boolean) => void;
}) {
  const isBoolean = typeof value === "boolean";
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium text-ink">{label}</span>
        <select
          aria-label={`${label} type`}
          className="rounded-lg border border-hairline bg-surface-card px-2 py-1 text-xs text-ink"
          value={isBoolean ? "boolean" : "string"}
          onChange={(event) =>
            onChange(event.target.value === "boolean" ? value === "true" || value === true : String(value ?? ""))
          }
        >
          <option value="string">Text</option>
          <option value="boolean">Boolean</option>
        </select>
      </div>
      {description && <p className="text-xs text-muted">{description}</p>}
      {isBoolean ? (
        <label className="flex items-center gap-2 text-sm text-ink">
          <input
            type="checkbox"
            checked={value === true}
            onChange={(event) => onChange(event.target.checked)}
          />
          {value ? "true" : "false"}
        </label>
      ) : (
        <input
          className={field}
          aria-label={label}
          value={typeof value === "string" ? value : ""}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </div>
  );
}

function DynamicMap({
  name,
  entrySchema,
  values,
  path,
  definitions,
  onChange,
}: {
  name: string;
  entrySchema: JsonSchema | boolean;
  values: Record<string, unknown>;
  path: (string | number)[];
  definitions: Record<string, JsonSchema>;
  onChange: (path: (string | number)[], value: unknown) => void;
}) {
  const [newName, setNewName] = useState("");
  const [nameError, setNameError] = useState("");
  const isRolesMap = name.toLowerCase().includes("role");
  const placeholder = isRolesMap ? "Role name" : "Key name";
  const addLabel = isRolesMap ? "Add role" : "Add entry";
  const removeLabel = isRolesMap ? "Remove role" : "Remove";

  function handleAdd() {
    const trimmed = newName.trim();
    if (!trimmed) {
      setNameError(`Enter a ${isRolesMap ? "role" : "key"} name.`);
      return;
    }
    if (trimmed in values) {
      setNameError(`"${trimmed}" already exists.`);
      return;
    }
    setNameError("");
    onChange(path, {
      ...values,
      [trimmed]: scaffoldSchemaValue(entrySchema, definitions),
    });
    setNewName("");
  }

  return (
    <div className="space-y-3">
      {Object.entries(values).map(([key, itemValue]) => (
        <div className="rounded-lg border border-hairline/70 bg-canvas p-3 space-y-2" key={key}>
          <div className="flex items-center justify-between gap-2">
            <strong className="text-sm font-semibold text-ink break-all">{key}</strong>
            <button
              className="text-xs font-medium text-error hover:underline"
              type="button"
              onClick={() => {
                const next = { ...values };
                delete next[key];
                onChange(path, next);
              }}
            >
              {removeLabel}
            </button>
          </div>
          {typeof entrySchema === "boolean" ? (
            <OpenJsonEntry
              label={key}
              value={itemValue}
              onCommit={(nextVal) => onChange([...path, key], nextVal)}
            />
          ) : (
            <SchemaField
              name={key}
              schema={entrySchema}
              value={itemValue}
              path={[...path, key]}
              definitions={definitions}
              hideObjectLegend
              onChange={onChange}
            />
          )}
        </div>
      ))}
      <div className="space-y-1">
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            className={field}
            aria-label={`New ${name} name`}
            placeholder={placeholder}
            value={newName}
            onChange={(event) => {
              setNewName(event.target.value);
              if (nameError) setNameError("");
            }}
          />
          <button
            type="button"
            className="shrink-0 rounded-lg border border-hairline bg-surface-card px-3 py-2 text-sm font-medium text-primary hover:bg-canvas"
            onClick={handleAdd}
          >
            {addLabel}
          </button>
        </div>
        {nameError && <p className="text-xs text-error">{nameError}</p>}
      </div>
    </div>
  );
}

function OpenJsonEntry({
  label,
  value,
  onCommit,
}: {
  label: string;
  value: unknown;
  onCommit: (next: unknown) => void;
}) {
  if (typeof value === "boolean") {
    return (
      <label className="flex items-center gap-2 text-sm text-ink">
        <input
          type="checkbox"
          checked={value}
          onChange={(event) => onCommit(event.target.checked)}
        />
        <span>{value ? "true" : "false"}</span>
      </label>
    );
  }
  if (typeof value === "number") {
    return (
      <input
        type="number"
        className={field}
        aria-label={label}
        value={String(value)}
        onChange={(event) => {
          const parsed = Number(event.target.value);
          if (Number.isFinite(parsed)) onCommit(parsed);
        }}
      />
    );
  }
  if (typeof value === "string") {
    return (
      <input
        className={field}
        aria-label={label}
        value={value}
        onChange={(event) => onCommit(event.target.value)}
      />
    );
  }
  return <JsonValueField label={`${label} (JSON)`} value={value ?? {}} onCommit={onCommit} />;
}

export function SchemaField({
  name,
  schema,
  value,
  path,
  definitions = {},
  isRoot = false,
  hideObjectLegend = false,
  onChange,
}: {
  name: string;
  schema: JsonSchema;
  value: unknown;
  path: (string | number)[];
  definitions?: Record<string, JsonSchema>;
  isRoot?: boolean;
  hideObjectLegend?: boolean;
  onChange: (path: (string | number)[], value: unknown) => void;
}) {
  const fieldSchema = resolveSchemaRef(schema, definitions);
  const title = schemaFieldTitle(name, fieldSchema);

  // Nullable unions (e.g. `Role.native`, `ModelEntry.options`, optional string overrides).
  const nullBranch = fieldSchema.anyOf?.find((candidate) => candidate.type === "null");
  const nonNullBranches = fieldSchema.anyOf?.filter((candidate) => candidate.type !== "null") ?? [];
  if (nullBranch && nonNullBranches.length === 1) {
    const nonNull = resolveSchemaRef(nonNullBranches[0], definitions);
    if (nonNull.type === "object" || nonNull.type === "array" || nonNull.properties || nonNull.items) {
      const enabled = value !== null && value !== undefined;
      return (
        <fieldset className="rounded-xl border border-hairline p-3 space-y-3">
          <label className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) =>
                onChange(path, event.target.checked ? scaffoldSchemaValue(nonNull, definitions) : null)
              }
            />
            <span>{title}</span>
            {fieldSchema.description && (
              <span className="text-xs font-normal text-muted">{fieldSchema.description}</span>
            )}
          </label>
          {enabled && (
            <SchemaField
              name={name}
              schema={nonNull}
              value={value}
              path={path}
              definitions={definitions}
              hideObjectLegend
              onChange={onChange}
            />
          )}
        </fieldset>
      );
    }

    return (
      <label className="block space-y-1 text-sm font-medium text-ink">
        <span>{title}</span>
        {fieldSchema.description && (
          <span className="block text-xs font-normal text-muted">{fieldSchema.description}</span>
        )}
        <input
          className={field}
          placeholder="Unset (null)"
          value={typeof value === "string" || typeof value === "number" ? String(value) : ""}
          onChange={(event) => onChange(path, event.target.value === "" ? null : event.target.value)}
        />
      </label>
    );
  }

  // `string | boolean` union (e.g. `fallback.rules.*.sequence.*.options` values).
  if (
    fieldSchema.anyOf?.length === 2 &&
    fieldSchema.anyOf.some((branch) => branch.type === "string") &&
    fieldSchema.anyOf.some((branch) => branch.type === "boolean")
  ) {
    return (
      <StringBooleanField
        label={title}
        description={fieldSchema.description}
        value={value}
        onChange={(next) => onChange(path, next)}
      />
    );
  }

  // Object schemas: fixed properties and/or additionalProperties maps.
  if (fieldSchema.type === "object" || fieldSchema.properties || fieldSchema.additionalProperties !== undefined) {
    const object = value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
    const properties = fieldSchema.properties ?? {};
    const dynamicSchema = !Object.keys(properties).length ? fieldSchema.additionalProperties : undefined;

    const inner = (
      <>
        {fieldSchema.description && !isRoot && !hideObjectLegend && (
          <p className="text-xs text-muted">{fieldSchema.description}</p>
        )}
        {Object.entries(properties).map(([key, child]) => (
          <div key={key} id={orchestrationFieldElementId([...path, key])}>
            <SchemaField
              name={key}
              schema={child}
              value={object[key]}
              path={[...path, key]}
              definitions={definitions}
              onChange={onChange}
            />
          </div>
        ))}
        {dynamicSchema !== undefined && dynamicSchema !== false && (
          <DynamicMap
            name={name}
            entrySchema={dynamicSchema}
            values={object}
            path={path}
            definitions={definitions}
            onChange={onChange}
          />
        )}
      </>
    );

    if (isRoot || hideObjectLegend) {
      return <div className="space-y-3">{inner}</div>;
    }

    return (
      <fieldset className="rounded-xl border border-hairline p-3 space-y-3">
        <legend className="px-1 text-sm font-semibold text-ink">{title}</legend>
        {inner}
      </fieldset>
    );
  }

  // Reorderable arrays (fallback sequences, driver_order, rules, models).
  if (fieldSchema.type === "array") {
    const values = Array.isArray(value) ? value : [];
    const itemSchema = fieldSchema.items ?? { type: "string" };
    return (
      <fieldset className="rounded-xl border border-hairline p-3 space-y-2.5">
        <legend className="px-1 text-sm font-medium text-ink">{title}</legend>
        {fieldSchema.description && <p className="text-xs text-muted">{fieldSchema.description}</p>}
        {values.map((item, index) => (
          <div key={index} className="rounded-lg bg-canvas border border-hairline/70 p-2.5 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-muted">
                #{index + 1}
              </span>
              <div className="flex items-center gap-2 text-xs">
                <button
                  type="button"
                  disabled={index === 0}
                  className="text-ink hover:underline disabled:opacity-40"
                  onClick={() => {
                    const next = [...values];
                    [next[index - 1], next[index]] = [next[index], next[index - 1]];
                    onChange(path, next);
                  }}
                >
                  Move up
                </button>
                <button
                  type="button"
                  disabled={index === values.length - 1}
                  className="text-ink hover:underline disabled:opacity-40"
                  onClick={() => {
                    const next = [...values];
                    [next[index], next[index + 1]] = [next[index + 1], next[index]];
                    onChange(path, next);
                  }}
                >
                  Move down
                </button>
                <button
                  type="button"
                  className="text-error hover:underline"
                  onClick={() => onChange(path, values.filter((_, at) => at !== index))}
                >
                  Remove
                </button>
              </div>
            </div>
            <SchemaField
              name={`${title} ${index + 1}`}
              schema={itemSchema}
              value={item}
              path={[...path, index]}
              definitions={definitions}
              hideObjectLegend
              onChange={onChange}
            />
          </div>
        ))}
        <button
          type="button"
          className="text-sm font-medium text-primary hover:underline"
          onClick={() => onChange(path, [...values, scaffoldSchemaValue(itemSchema, definitions)])}
        >
          Add {title.toLowerCase()}
        </button>
      </fieldset>
    );
  }

  if (fieldSchema.type === "boolean") {
    return (
      <label className="flex items-center gap-2 text-sm text-ink">
        <input
          type="checkbox"
          checked={value === true}
          onChange={(event) => onChange(path, event.target.checked)}
        />
        <span>{title}</span>
        {fieldSchema.description && <span className="text-xs text-muted">{fieldSchema.description}</span>}
      </label>
    );
  }

  if (fieldSchema.type === "integer" || fieldSchema.type === "number") {
    return (
      <label className="block space-y-1 text-sm font-medium text-ink">
        <span>{title}</span>
        {fieldSchema.description && (
          <span className="block text-xs font-normal text-muted">{fieldSchema.description}</span>
        )}
        <input
          type="number"
          className={field}
          value={typeof value === "number" ? String(value) : ""}
          onChange={(event) => {
            const parsed = Number(event.target.value);
            onChange(path, Number.isFinite(parsed) ? parsed : 0);
          }}
        />
      </label>
    );
  }

  if (!fieldSchema.type && value && typeof value === "object") {
    return <JsonValueField label={title} value={value} onCommit={(next) => onChange(path, next)} />;
  }

  const choices = fieldSchema.enum ??
    fieldSchema.anyOf?.flatMap((item) => item.enum ?? ("const" in item ? [item.const] : []));
  const hasOffSwitch = choices?.includes("off");

  if (hasOffSwitch) {
    return (
      <div className="space-y-1.5">
        <label className="block space-y-1 text-sm font-medium text-ink">
          <span>{title}</span>
          {fieldSchema.description && (
            <span className="block text-xs font-normal text-muted">{fieldSchema.description}</span>
          )}
          <select
            className={field}
            value={value === "off" ? "off" : "model"}
            onChange={(event) => onChange(path, event.target.value === "off" ? "off" : "")}
          >
            <option value="model">Choose a model</option>
            <option value="off">Off</option>
          </select>
        </label>
        {value !== "off" && (
          <input
            className={field}
            aria-label={`${title} model`}
            placeholder="Model identifier (e.g. claude-haiku-5-5)"
            value={typeof value === "string" ? value : ""}
            onChange={(event) => onChange(path, event.target.value)}
          />
        )}
      </div>
    );
  }

  if (choices?.length) {
    const stringValue = value == null ? "" : String(value);
    const hasCurrent = choices.some((option) => String(option) === stringValue);
    return (
      <label className="block space-y-1 text-sm font-medium text-ink">
        <span>{title}</span>
        {fieldSchema.description && (
          <span className="block text-xs font-normal text-muted">{fieldSchema.description}</span>
        )}
        <select
          className={field}
          value={stringValue}
          onChange={(event) => onChange(path, event.target.value)}
        >
          {stringValue === "" && <option value="" disabled>Select…</option>}
          {stringValue !== "" && !hasCurrent && <option value={stringValue}>{stringValue}</option>}
          {choices.map((option) => (
            <option key={String(option)} value={String(option)}>
              {String(option)}
            </option>
          ))}
        </select>
      </label>
    );
  }

  const stringValue = typeof value === "string" || typeof value === "number" ? String(value) : "";
  const isMultiline =
    (fieldSchema.maxLength ?? 0) > 200 ||
    name.includes("prompt") ||
    name.includes("template") ||
    stringValue.includes("\n") ||
    stringValue.length > 100;

  return (
    <label className="block space-y-1 text-sm font-medium text-ink">
      <span>{title}</span>
      {fieldSchema.description && (
        <span className="block text-xs font-normal text-muted">{fieldSchema.description}</span>
      )}
      {isMultiline ? (
        <textarea
          rows={8}
          className={`${field} min-h-36 font-mono text-xs resize-y`}
          value={stringValue}
          onChange={(event) => onChange(path, event.target.value)}
        />
      ) : (
        <input
          className={field}
          value={stringValue}
          onChange={(event) => onChange(path, event.target.value)}
        />
      )}
    </label>
  );
}
