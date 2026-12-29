"""Coordinator-pinned AI reviews. No human attestation or release authorization."""

from pathlib import Path
import hashlib, json, sys, uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "research/shared"))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text())


def write(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def author_id(d):
    a = read(d / "editorial-self-review.json")["author"]
    return str(uuid.UUID(a.split()[-1]))


ROLES = ("finance", "visual")


def require(b, label):
    if not b:
        raise ValueError(label)


def seal(d):
    b = read(d / "binding.json")
    files = (
        set(b["files"])
        | {
            "editorial-self-review.json",
            "binding.json",
            "strict.json",
            "recalc.json",
            "review.html",
        }
        | {p.name for p in d.glob("peer-*.html")}
    )
    require(len(list(d.glob("peer-*.html"))) == 2, "PEERS")
    return dict(
        author=author_id(d),
        author_kind="AI",
        human="NOT_CHECKED",
        binding=b,
        files={p: sha(d / p) for p in sorted(files)},
    )


def template(d, r):
    b = read(d / "binding.json")
    return dict(
        role=r,
        identity_type="AI",
        session_id=None,
        model=None,
        decision=None,
        p0=None,
        manifest_sha256=sha(d / "manifest.json"),
        figures={
            k: dict(
                evidence=None,
                counterexample=None,
                decision=None,
                scores={
                    r[0].upper().replace("F", "R") + str(i): None
                    for i in range(1, 6 if r == "finance" else 7)
                },
            )
            for k in b["figures"]
        },
    )


def check(d, pins, author):
    require(len(pins) == 7, "MISSING_COORDINATOR_PINS")
    require(
        pins[0] == sha(d / "manifest.json") and read(d / "manifest.json") == seal(d),
        "MANIFEST",
    )
    b = read(d / "binding.json")
    a = read(d / "editorial-self-review.json")
    require(
        a["review_binding"] == b == read(d / "strict.json")["review_binding"]
        and author_id(d) == author
        and "AI" in a["author"].split(),
        "AUTHOR",
    )
    require(
        all(sha(d / x) == v for x, v in b["files"].items())
        and b["source"] == sha(d / "original.pdf"),
        "INPUT",
    )
    initial = read(d / "strict.json")
    require(
        initial["strict_requested"] is True
        and initial["verdict"] == "BLOCK"
        and initial["blocker_count"] == 1
        and initial["revision_count"] == 0
        and initial["independent_human_review"] == "NOT_CHECKED"
        and [j["code"] for j in initial["issues"]] == ["INDEPENDENT_REVIEW_UNBOUND"],
        "INITIAL_GATES",
    )
    texts = set()
    seen = {author}
    packet = dict(
        binding=b,
        author_review_sha256=sha(d / "editorial-self-review.json"),
        identity_type="AI",
        manifest_sha256=pins[0],
        human="NOT_CHECKED",
    )
    for r, pos in zip(ROLES, [1, 4]):
        path, expected, identity = pins[pos : pos + 3]
        path = Path(path)
        raw = path.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected, "DIGEST")
        x = json.loads(raw)
        t = template(d, r)
        require(
            x["role"] == r
            and x["identity_type"] == "AI"
            and x["manifest_sha256"] == pins[0],
            "ROLE",
        )
        require(
            str(uuid.UUID(identity)) == x["session_id"] == identity
            and uuid.UUID(identity).int != 0
            and identity not in seen
            and isinstance(x["model"], str)
            and x["model"].strip(),
            "INDEPENDENCE",
        )
        seen.add(identity)
        require(
            x["decision"] == "PASS"
            and x["p0"] is False
            and set(x["figures"]) == set(t["figures"]),
            "DECISION",
        )

        for k, v in x["figures"].items():
            require(
                v["decision"] == "PASS"
                and all(
                    isinstance(v[n], str)
                    and len(v[n].strip()) >= 20
                    and "NOT_CHECKED" not in v[n]
                    for n in ("evidence", "counterexample")
                ),
                "EVIDENCE",
            )
            require(
                v["evidence"].strip() not in texts
                and v["evidence"].strip() != v["counterexample"].strip(),
                "DUPLICATE",
            )
            texts.add(v["evidence"].strip())
            z = v["scores"]
            require(
                z.keys() == t["figures"][k]["scores"].keys()
                and all(type(q) == int and q in (2, 3) for q in z.values())
                and sum(z.values()) * 2 >= 5 * len(z),
                "SCORES",
            )
        packet[r] = dict(
            reviewer="AI:" + identity,
            model=x["model"],
            decision=x["decision"],
            receipt_sha256=expected,
            figures={
                k: v["evidence"] + " / " + v["counterexample"]
                for k, v in x["figures"].items()
            },
        )
    return packet


def recheck(root, d, pins, author):
    from autonomous_editorial_audit import audit_dossier

    packet = check(d, pins, author)
    data = json.dumps(packet, sort_keys=True, ensure_ascii=False).encode()
    digest = hashlib.sha256(data).hexdigest()
    out = root / "work" / "team-review-returns" / pins[0] / digest
    out.mkdir(parents=True, exist_ok=True)
    path = out / "bound-ai.json"
    if not path.exists():
        path.write_bytes(data)
    require(sha(path) == digest, "PACKET_DRIFT")
    result = audit_dossier(
        root,
        d,
        d / "report.html",
        strict=True,
        independent_receipt=path,
        trusted_receipt_sha256=digest,
    )
    require(
        check(d, pins, author) == packet
        and result["review_binding"] == packet["binding"],
        "RECHECK_DRIFT",
    )
    result.update(
        publication_authorized=False,
        review_type="AI",
        receipt_sha256=digest,
        manifest_sha256=pins[0],
        prior_strict_sha256=sha(d / "strict.json"),
        reviewers={k: packet[k]["reviewer"] for k in ROLES},
    )
    target = out / "strict-ai.json"
    write(target, result)
    print(target, sha(target))
    require(
        not result["issues"]
        and result["blocker_count"] == result["revision_count"] == 0
        and result["strict_requested"]
        and result["independent_human_review"] == "NOT_CHECKED"
        and result.get("bound_external_decisions")
        == dict(finance="PASS", visual="PASS")
        and result["verdict"] == "READY_FOR_HUMAN_INDEPENDENT_REVIEW_NOT_CERTIFIED",
        "STRICT_BLOCK",
    )
    return result


def catalog_preview(root, d, row):
    """Exercise a proposed registration against the existing catalog, in memory only."""
    from copy import deepcopy

    sys.path.insert(0, str(ROOT / "site"))
    from portal_builder import build

    catalog = read(root / "site/research_catalog.json")
    row = deepcopy(row)
    require(
        not any(
            k in row for k in ("legacy_ledger", "source_publication", "parent_href")
        ),
        "ROW_SOURCE",
    )
    require(
        row["href"].startswith("/") and ".." not in Path(row["href"]).parts, "ROW_ROUTE"
    )
    require(not (root / "public" / row["href"][1:]).exists(), "EXISTING_ROUTE")
    row["source_publication"] = str(d.resolve())
    catalog["issuers"].append(row)
    catalog["published_issuer_count"] += 1
    build(catalog)
    return row["href"]


def prepare(d):
    """Create a manifest and blank input forms once, never replace a return."""
    from autonomous_editorial_audit import review_binding

    require(
        read(d / "binding.json") == review_binding(d, d / "report.html"),
        "STALE_BINDING",
    )
    names = ("manifest", "finance", "visual")
    require(not any((d / (n + ".json")).exists() for n in names), "FROZEN")
    for n in names:
        value = seal(d) if n == "manifest" else template(d, n)
        with (d / (n + ".json")).open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    return sha(d / "manifest.json")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "prepare":
        d = Path(sys.argv[2]).resolve()
        require(d.is_relative_to(ROOT / "work"), "DOSSIER_LOCATION")
        print("UNREVIEWED", prepare(d))
        return
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dossier", type=Path)
    parser.add_argument("author_uuid")
    parser.add_argument("manifest_sha256")
    for role in ROLES:
        for suffix in ("file", "sha256", "uuid"):
            parser.add_argument(role + "_" + suffix)
    parser.add_argument(
        "--catalog-row", type=Path, help="Optional new issuer row, dry run only"
    )
    args = parser.parse_args()
    d = args.dossier.resolve()
    require(d.is_relative_to(ROOT / "work"), "DOSSIER_LOCATION")
    pins = [
        args.manifest_sha256,
        args.finance_file,
        args.finance_sha256,
        args.finance_uuid,
        args.visual_file,
        args.visual_sha256,
        args.visual_uuid,
    ]
    recheck(ROOT, d, pins, args.author_uuid)
    if args.catalog_row:
        print("CATALOG_PREVIEW_ONLY", catalog_preview(ROOT, d, read(args.catalog_row)))
    print("AI_EVIDENCE_ONLY human=NOT_CHECKED publication_authorized=false")


if __name__ == "__main__":
    main()
