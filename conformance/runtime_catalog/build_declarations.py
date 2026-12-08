"""Import release schema declarations from the protocol inventories and the instruction registry."""
import argparse
import json
from pathlib import Path


def sources(specs, interfaces):
    catalog = json.loads((specs / "runtime_baseline_catalog.json").read_bytes())
    tables = {row["id"]: row for row in json.loads((specs / "state_table_inventory.json").read_bytes())["fields"]}
    payloads = dict(line.split("\t") for line in interfaces.read_text().splitlines())
    groups = [[], [], []]
    for item in catalog["definitions"]:
        kind, name = item["kind"], item["name"]
        if kind == "Interface":
            groups[0].append([name, f"norito:{payloads[name]}@0.0.2"])
        elif kind == "Storage":
            info = tables[name]
            key = info["key"] if info["shape"] == "table" else ""
            groups[1].append([name, key, info["value"]])
        elif kind == "Permission":
            groups[2].append([name])
    return groups


def generate(groups):
    text = """// Frozen V1 declarations from specs/runtime_baseline_catalog.json, the built-in
// instruction schema registry and specs/state_table_inventory.json.
// Rebuild with conformance/runtime_catalog/build_declarations.py.
fn row(data: &[u8], wanted: usize, out: &mut [u8]) -> Option<usize> {
    let mut i: usize = 0;
    let mut line: usize = 0;
    let mut start: usize = 0;
    while i < data.len()
        decreases data.len() - i
    {
        if data[i] == 10 {
            if line == wanted {
                let n = i - start;
                if n > out.len() {
                    return None;
                }
                let mut j: usize = 0;
                while j < n
                    decreases n - j
                {
                    out[j] = data[start + j];
                    j += 1;
                }
                return Some(n);
            }
            start = i + 1;
            line += 1;
        }
        i += 1;
    }
    None
}
"""
    for group, items in zip(["interface", "storage", "permission"], groups, strict=True):
        text += f"pub fn {group}(index: usize, out: &mut [u8]) -> Option<usize> {{\n    match index / 8 {{\n"
        for j in range(0, len(items), 8):
            literal = "".join("\t".join(line) + "\n" for line in items[j:j + 8])
            text += f"        {j//8} => {{\n            let names = b{json.dumps(literal)};\n            row(&names, index % 8, &mut out)\n        }}\n"
        text += "        _ => None,\n    }\n}\n"
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("specs", type=Path)
    parser.add_argument("interfaces", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    args.destination.write_text(generate(sources(args.specs, args.interfaces)))
