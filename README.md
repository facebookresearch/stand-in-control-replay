# Stand-in explanation clean-control counts

This reader recounts recorded false alarms on clean image controls for two groups of stand-in explanations: generated and retrieved. It sums grouped counts and compares the result to a separate frozen reporting table. It does not inspect images, query classifiers, generate stand-ins, or score a new example.

## Run offline

Use Linux and CPython 3.12. Start from a clean extraction with regular `0644` files and `0755` workflow directories. No dependencies or downloads are required. Set `READER_PIN` to the SHA-256 of `TREE.json` from the independently reviewed source or a trusted receipt.

```sh
python3.12 -I -B replay.py verify --manifest-sha256 "$READER_PIN"
python3.12 -I -B replay.py replay --manifest-sha256 "$READER_PIN"
PYTHONNOUSERSITE=1 python3.12 -B -m unittest -v test_replay
python3.12 -I -B replay.py verify --manifest-sha256 "$READER_PIN"
```

`observations.json` contains grouped counts; `reference.json` is comparison-only. `frozen_*` and `domain_*` refer to the two recorded scoring variants. `gray` counts gray flags; `any` counts records with at least one flag, not the sum of separate flag counts. Their denominator is the number of controls in the corresponding cohort. The retrieved cohort's 169 drawing-group gray flags include the 150 sketch flags; both use the 184 gray flags as denominator, not all 528 controls. The generated group recorded no gray flags among 60 controls, but one control had a flag under the original any-flag measure. A zero gray count is not a zero overall false-alarm rate. Do not treat the cohorts as paired or infer a causal effect.

The program exits nonzero on integrity or comparison failure. The workflow verifies its own commit; only a separate trusted pin identifies a particular reviewed snapshot. This is a narrow recount, not whole-study reproduction or human validation. This is an unpublished review snapshot, not a public release or an
anonymous reviewer download. Distribution remains a separate decision.

## License

The reader code uses the MIT license in [LICENSE](LICENSE). This does not
change the scope of the reader or license the original study materials.
