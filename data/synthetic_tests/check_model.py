"""Run the supplied Early Signal detector on all synthetic Excel workbooks."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
DATE_FORMAT = "%d.%m.%Y %H:%M:%S"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path, help="directory containing detect.py, data and results")
    parser.add_argument("--out", type=Path, default=HERE / "model_results.csv")
    args = parser.parse_args()
    project = args.project.resolve()
    sys.path.insert(0, str(project))
    import detect

    summary = json.loads((project / "results/summary.json").read_text(encoding="utf-8"))
    limit = summary["thresholds"]["fusion_score"]
    archive = detect.load_xlsx(project / "data/Обучающая выборка.xlsx")
    reference = detect.RegimeReference(archive.iloc[:int(len(archive) * .6)])
    manifest = pd.read_csv(HERE / "manifest.csv", keep_default_na=False)
    results = []
    minute_scores = []
    for _, pair in manifest.groupby("pair", sort=False):
        control = None
        for row in pair.sort_values("variant", key=lambda s: s.ne("control")).itertuples():
            raw = detect.load_xlsx(HERE / "inputs" / (row.id + ".xlsx"))
            blocks = []
            for block in detect.blocks(raw):
                scores = detect.score(block)[0]
                scores = detect.compare_alarms(scores, limit)
                blocks.append(reference.compare(block, scores, limit))
            scores = pd.concat(blocks).set_index("time")
            minute_scores.append(scores.reset_index().assign(id=row.id))
            flags = scores.adaptive_alarm
            if row.variant == "control":
                control = flags.copy()
            assert flags.index.equals(control.index)
            drop = pd.to_datetime(row.drop, format=DATE_FORMAT)
            unload = pd.to_datetime(row.unload, format=DATE_FORMAT)
            marked = scores.index < drop
            if row.first_added:
                onset = pd.to_datetime(row.first_added, format=DATE_FORMAT)
                marked &= scores.index >= onset
            else:
                marked &= False
            observed = flags.index[marked & flags & ~control]
            first = observed.min()
            baseline = flags.index[marked & scores.alarm].min()
            reduced = (scores.index >= unload) & (scores.index < drop)
            results.append(dict(id=row.id, variant=row.variant, strength=row.strength,
                episodes=int((flags & ~flags.shift(fill_value=False)).sum()),
                first_alarm=flags.index[flags].min(),
                alarm_minutes=int(flags.sum()),
                first_standard_in_window=baseline,
                first_adaptive_in_window=flags.index[marked & flags].min(),
                first_adaptive_exclusive=first,
                lead_minutes=(drop-first).total_seconds()/60 if pd.notna(first) else None,
                reduced_minutes=int(reduced.sum()),
                reduced_joint_scores=int(scores.loc[reduced, ["fusion_score","regime_score"]].notna().any(axis=1).sum()),
                reduced_dose_scores=int(scores.loc[reduced, ["vibration_dose","regime_vibration_dose"]].notna().any(axis=1).sum())))
    pd.DataFrame(results).to_csv(args.out, index=False, encoding="utf-8-sig", date_format=DATE_FORMAT)
    detail = pd.concat(minute_scores, ignore_index=True)
    detail = detail[["id", *detail.columns.drop("id")]]
    detail.to_csv(args.out.with_name(args.out.stem + "_minutes.csv"), index=False,
                  encoding="utf-8-sig", date_format=DATE_FORMAT, float_format="%.8g")
    print(args.out)


if __name__ == "__main__":
    main()
