"""Stream RAI entity instances for the ontology data tab (SSE events).

Yields a sequence of dicts:
  {"event": "init",      "types": [...], "rels": [...]}
  {"event": "type_data", "type_name": "...", "nodes": [...]}
  {"event": "rel_data",  "rel_name": "...",  "nodes": [...], "edges": [...]}
  {"event": "done"}
"""
import sys, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import connection

from relationalai.semantics.frontend.base import Concept as _Concept
from relationalai.semantics import where

LABEL_PROPS = ["name", "inat_id", "ecosite_id", "index", "osm_id", "date", "code", "number"]


def _all_concepts() -> dict[str, "_Concept"]:
    result: dict[str, "_Concept"] = {}
    seen: set[int] = set()
    for mod in sys.modules.values():
        if not hasattr(mod, "__dict__"):
            continue
        for var_name, obj in mod.__dict__.items():
            if isinstance(obj, _Concept) and id(obj) not in seen:
                seen.add(id(obj))
                result[var_name] = obj
    return result


def _build_pred_map(pred_names: set[str]) -> dict:
    """Scan imported modules for callables whose names match metamodel predicate names."""
    result: dict = {}
    seen: set[int] = set()
    for mod in sys.modules.values():
        if not hasattr(mod, "__dict__"):
            continue
        for var_name, obj in mod.__dict__.items():
            if var_name in pred_names and callable(obj) and not isinstance(obj, type) and id(obj) not in seen:
                seen.add(id(obj))
                result[var_name] = obj
    return result


def _build_type_props(mm: dict) -> dict[str, set[str]]:
    type_map = {t["id"]: t for t in mm["types"]}

    def collect(tid: str, visited: set) -> set[str]:
        if tid in visited:
            return set()
        visited.add(tid)
        t = type_map.get(tid)
        if not t:
            return set()
        props = set(t["properties"])
        for sup in t["supertypes"]:
            props |= collect(sup, visited)
        return props

    return {t["id"]: collect(t["id"], set()) for t in mm["types"]}


def _find_label(concept: "_Concept", own_props: set[str], all_props: set[str]):
    """Return (ref, label_attr) using the best declared label property, or (None, None).

    Own properties are tried before inherited ones so that e.g. H3Cell uses `index`
    rather than the inherited (but unpopulated) `name` from Entity.
    """
    ref = concept.ref()
    inherited = all_props - own_props
    for prop_set in (own_props, inherited):
        for prop in LABEL_PROPS:
            if prop not in prop_set:
                continue
            try:
                attr = getattr(ref, prop)
                if attr is not None:
                    return ref, attr
            except AttributeError:
                continue
    return None, None


def stream(limit: int = 20, verbose: bool = False):
    """Generator that yields SSE event dicts one query at a time (sequential)."""
    def log(msg: str) -> None:
        if verbose:
            print(f"[stream] {msg}", flush=True)

    config = connection.load_config()
    connection.setup(config)

    mm = json.loads((Path(__file__).parent / "metamodel.json").read_text())
    concepts = _all_concepts()
    type_props = _build_type_props(mm)

    _nan = frozenset({"nan", "none", "null", ""})

    def make_node(type_name: str, label) -> dict | None:
        s = str(label)
        if s.lower() in _nan:
            return None
        return {"id": f"{type_name}:{s}", "label": s, "type": type_name}

    # Build pred_map by auto-discovering callables matching predicate names in metamodel
    pred_names = {r["name"] for r in mm["relationships"] if r.get("kind") == "predicate"}
    pred_map = _build_pred_map(pred_names)

    # ── Pre-scan queryable types ───────────────────────────────────────────────
    qt = []
    for t in mm["types"]:
        c = concepts.get(t["id"])
        if c is None:
            log(f"SKIP {t['id']} — no concept")
            continue
        own   = set(t["properties"])
        all_p = type_props.get(t["id"], set())
        ref, label_attr = _find_label(c, own, all_p)
        if ref is None:
            log(f"SKIP {t['id']} — no label property in {all_p & set(LABEL_PROPS)}")
            continue
        qt.append((t, ref, label_attr))

    # ── Pre-scan queryable relationships ──────────────────────────────────────
    qr = []
    for rel in mm["relationships"]:
        from_t, to_t, rel_name = rel["from"], rel["to"], rel["name"]
        from_c = concepts.get(from_t)
        to_c   = concepts.get(to_t)
        if from_c is None or to_c is None:
            continue
        from_mm = next((t for t in mm["types"] if t["id"] == from_t), None)
        to_mm   = next((t for t in mm["types"] if t["id"] == to_t),   None)
        from_ref, from_label = _find_label(
            from_c, set(from_mm["properties"]) if from_mm else set(), type_props.get(from_t, set()))
        to_ref, to_label = _find_label(
            to_c,   set(to_mm["properties"])   if to_mm   else set(), type_props.get(to_t,   set()))
        if from_label is None or to_label is None:
            log(f"SKIP rel {rel_name} — missing label")
            continue
        kind = rel.get("kind")
        if kind == "attribute":
            callable_ = getattr(from_c, rel_name, None)
            if callable_ is None:
                continue
        elif kind == "predicate":
            callable_ = pred_map.get(rel_name)
            if callable_ is None:
                log(f"SKIP pred {rel_name} — not found in imported modules")
                continue
        else:
            continue
        qr.append((rel, callable_, from_t, to_t, from_ref, from_label, to_ref, to_label))

    yield {
        "event": "init",
        "types": [t["id"] for t, *_ in qt],
        "rels":  list(dict.fromkeys(r[0]["name"] for r in qr)),
    }

    # ── Entity instances ───────────────────────────────────────────────────────
    for t, ref, label_attr in qt:
        try:
            df = where(label_attr).select(label_attr).to_df()
            nodes: list[dict] = []
            if df is not None and not df.empty:
                for val in df.iloc[:, 0].head(limit):
                    n = make_node(t["id"], val)
                    if n:
                        nodes.append(n)
            log(f"{t['id']}: {len(nodes)} nodes")
        except Exception as exc:
            log(f"{t['id']}: ERROR — {exc}")
            nodes = []
        yield {"event": "type_data", "type_name": t["id"], "nodes": nodes}

    # ── Relationships ──────────────────────────────────────────────────────────
    for rel, callable_, from_t, to_t, from_ref, from_label, to_ref, to_label in qr:
        rel_name = rel["name"]
        try:
            df = (
                where(callable_(from_ref, to_ref))
                .select(from_label, to_label)
                .to_df()
            )
            nodes_map: dict[str, dict] = {}
            edges: list[dict] = []
            if df is not None and not df.empty:
                cols = list(df.columns)
                for _, row in df.head(limit).iterrows():
                    src_n = make_node(from_t, row[cols[0]])
                    tgt_n = make_node(to_t,   row[cols[1]])
                    if src_n is None or tgt_n is None:
                        continue
                    nodes_map[src_n["id"]] = src_n
                    nodes_map[tgt_n["id"]] = tgt_n
                    edges.append({"source": src_n["id"], "target": tgt_n["id"], "label": rel_name})
            log(f"rel {rel_name}: {len(edges)} edges")
        except Exception as exc:
            log(f"rel {rel_name}: ERROR — {exc}")
            nodes_map, edges = {}, []
        yield {"event": "rel_data", "rel_name": rel_name,
               "nodes": list(nodes_map.values()), "edges": edges}

    yield {"event": "done"}


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("-v", "--verbose", action="store_true", default=True)
    args = p.parse_args()
    for ev in stream(limit=args.limit, verbose=args.verbose):
        print(ev)
