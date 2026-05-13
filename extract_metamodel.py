import sys, json, re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import connection

BUILTINS = {
    "DataSource", "Any", "AnyEntity", "Numeric", "Number", "Number(38,14)",
    "ScaledNumber", "TypeVar", "EntityTypeVar", "Field", "Relation", "Type",
    "Enum", "Boolean", "String", "Date", "DateTime", "Float", "Hash",
    "Number(38,0)", "Number(19,0)", "Nanoseconds", "Microseconds", "Milliseconds",
    "Seconds", "Minutes", "Hours", "Days", "Weeks", "Months", "Years",
}

OPERATORS = {
    "+", "-", "*", "/", "//", "^", "%", "=", "<", "<=", ">", ">=", "!=",
    "cast", "unique", "output_value_is_key",
    "string", "concat", "join", "contains", "ends_with", "starts_with", "len",
    "levenshtein", "like", "lower", "upper", "replace", "split", "strip",
    "substring", "regex_match",
    "construct_date", "construct_date_from_datetime", "construct_datetime_ms_tz",
    "parse_date", "date_format", "date_year", "date_quarter", "date_month",
    "date_week", "date_day", "date_dayofyear", "date_weekday", "date_add",
    "date_subtract", "date_diff", "parse_datetime", "datetime_format",
    "datetime_year", "datetime_quarter", "datetime_month", "datetime_week",
    "datetime_day", "datetime_dayofyear", "datetime_hour", "datetime_minute",
    "datetime_second", "datetime_weekday", "datetime_add", "datetime_subtract",
    "datetime_diff", "datetime_now", "dates_period_days",
    "datetimes_period_milliseconds", "nanosecond", "microsecond", "millisecond",
    "second", "minute", "hour", "day", "week", "month", "year",
}

PRED_RE = re.compile(r"^(\w+?)_\d+__(\w+)__(\w+?)_\d+_\w+$")


def _build_source_to_attr_name():
    from relationalai.semantics.frontend.base import Concept as _Concept
    mapping = {}
    seen = set()
    for mod in sys.modules.values():
        if not hasattr(mod, "__dict__"):
            continue
        for obj in mod.__dict__.values():
            if isinstance(obj, _Concept) and id(obj) not in seen:
                seen.add(id(obj))
                for attr_name, rel in obj._relationships.items():
                    src = rel._source
                    key = (src.file, src._lasti, id(src._pycode))
                    mapping[key] = attr_name
    return mapping


def extract():
    config = connection.load_config()
    connection.setup(config)
    model = connection.get_model(config)

    mm = model.to_metamodel()
    source_to_attr = _build_source_to_attr_name()

    domain_types = {}
    for t in mm.types:
        if t.name not in BUILTINS:
            supers = [s.name for s in t.super_types if s.name not in BUILTINS]
            domain_types[t.name] = {"id": t.name, "supertypes": supers, "properties": []}

    relationships = []
    seen_preds = set()
    for r in mm.relations:
        hit = PRED_RE.match(r.name)
        if hit:
            rel_name = hit.group(2)
            fields = list(r.fields)
            if len(fields) == 2:
                from_type = getattr(fields[0].type, "name", None)
                to_type = getattr(fields[1].type, "name", None)
                key = (rel_name, from_type, to_type)
                if from_type and to_type and key not in seen_preds:
                    seen_preds.add(key)
                    relationships.append({"name": rel_name, "from": from_type, "to": to_type, "kind": "predicate"})

    for r in mm.relations:
        if r.name in OPERATORS or PRED_RE.match(r.name):
            continue
        fields = list(r.fields)
        if len(fields) == 2:
            from_type = getattr(fields[0].type, "name", None)
            to_type = getattr(fields[1].type, "name", None)
            src = r.source
            src_key = (src.file, src._lasti, id(src._pycode))
            prop_name = source_to_attr.get(src_key, fields[1].name)
            if from_type and from_type in domain_types:
                if to_type and to_type in domain_types:
                    key = (prop_name, from_type, to_type)
                    if key not in seen_preds:
                        seen_preds.add(key)
                        relationships.append({"name": prop_name, "from": from_type, "to": to_type, "kind": "attribute"})
                else:
                    props = domain_types[from_type]["properties"]
                    if prop_name not in props:
                        props.append(prop_name)

    return {"types": list(domain_types.values()), "relationships": relationships}


if __name__ == "__main__":
    out = Path(__file__).parent / "metamodel.json"
    data = extract()
    out.write_text(json.dumps(data, indent=2))
    print(f"Wrote {len(data['types'])} types and {len(data['relationships'])} relationships → {out}")
