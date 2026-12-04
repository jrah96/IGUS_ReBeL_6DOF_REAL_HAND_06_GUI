# Optional hardware SDKs

Simulation mode and camera workflows run without these SDKs. Live ReBeL arm and RealHand O6 communication requires the vendor/research SDK source trees:

```text
sdk/cri_lib/                 # contains the cri_lib Python package
sdk/realhand/src/            # contains the realhand Python package
```

The source copy supplied for this portable project did not contain materialized SDK files; the OneDrive folders were cloud placeholders. Obtain the SDKs through the lab's approved distribution and place them at the paths above, or set `sdk_paths` in `config.json` to approved absolute paths. Do not commit proprietary SDKs unless redistribution is authorized.
