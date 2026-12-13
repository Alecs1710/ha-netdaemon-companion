"""Generate model.json and Code.cs from the sample automations and pools (for the C# tests)."""
import json
import pathlib
import sys

import yaml

sys.path.append(str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
import generator  # noqa: E402

out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
samples = pathlib.Path(__file__).parent / "samples"
shapes = {}
for path in sorted((samples / "shapes").glob("*.yaml")):
    shape = generator.normalize_shape(yaml.safe_load(path.read_text(encoding="utf-8")))
    shapes[shape["id"]] = shape
for shape in shapes.values():
    if problems := generator.validate_shape(shape, set(shapes)):
        sys.exit(f"shape {shape['id']}: {problems}")
pools = [generator.normalize_pool(yaml.safe_load(p.read_text(encoding="utf-8"))) for p in sorted((samples / "pools").glob("*.yaml"))]
pool_ids = {p["id"] for p in pools}
pool_shapes = {p["id"]: p.get("shape") for p in pools}
_sid = lambda p: p.get("shape") or ((generator.first_type(p, pool_shapes) or (None, None))[1] if p.get("same_type") else None)  # noqa: E731
slots_of = {p["id"]: generator.slot_names(shapes[_sid(p)]) for p in pools if _sid(p) in shapes}
for p in pools:
    problems = generator.validate_pool(p, pool_ids, shapes, pool_shapes)
    if problems:
        sys.exit(f"pool {p['id']}: {problems}")
automations = []
pools = [generator.fill_linked(p, shapes) for p in pools]
for sample in sorted(samples.glob("*.yaml")):
    defn = yaml.safe_load(sample.read_text(encoding="utf-8"))
    problems = generator.validate(defn, pool_ids, slots_of)
    if problems:
        sys.exit(f"{sample.name}: {problems}")
    automations.append(generator.normalize(defn))
(out / "Code.cs").write_text(generator.generate_code(automations), encoding="utf-8")
(out / "model.json").write_text(json.dumps(generator.model(automations, pools), indent=1), encoding="utf-8")
print(f"generated Code.cs and model.json ({len(automations)} automations, {len(pools)} pools)")
