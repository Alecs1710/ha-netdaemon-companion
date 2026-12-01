"""Generate C# for every sample automation and pool into a folder (for the C# source-mode compile test)."""
import pathlib
import sys

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "companion"))
import generator  # noqa: E402

out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
samples = pathlib.Path(__file__).parent / "samples"
pools = [generator.normalize_pool(yaml.safe_load(p.read_text(encoding="utf-8"))) for p in sorted((samples / "pools").glob("*.yaml"))]
pool_ids = {p["id"] for p in pools}
for p in pools:
    problems = generator.validate_pool(p, pool_ids)
    if problems:
        sys.exit(f"pool {p['id']}: {problems}")
(out / "Pools.cs").write_text(generator.generate_pools(pools), encoding="utf-8")
print(f"generated Pools.cs ({len(pools)} pools)")
for sample in sorted(samples.glob("*.yaml")):
    defn = yaml.safe_load(sample.read_text(encoding="utf-8"))
    problems = generator.validate(defn, pool_ids)
    if problems:
        sys.exit(f"{sample.name}: {problems}")
    d = generator.normalize(defn)
    (out / f"{d['id']}.cs").write_text(generator.generate(defn), encoding="utf-8")
    print(f"generated {d['id']}.cs")
