"""Generate C# for every sample automation into a folder (used by the C# source-mode compile test)."""
import pathlib
import sys

import yaml

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "app"))
import generator  # noqa: E402

out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
for sample in sorted((pathlib.Path(__file__).parent / "samples").glob("*.yaml")):
    defn = yaml.safe_load(sample.read_text(encoding="utf-8"))
    problems = generator.validate(defn)
    if problems:
        sys.exit(f"{sample.name}: {problems}")
    d = generator.normalize(defn)
    (out / f"{d['id']}.cs").write_text(generator.generate(defn), encoding="utf-8")
    print(f"generated {d['id']}.cs")
