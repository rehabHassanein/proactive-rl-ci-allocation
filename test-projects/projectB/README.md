# projectB

The controlled-experiment workload: 23 CI jobs with diverse resource profiles,
all declared with `needs: []` so every pipeline runs them in parallel,
making each pipeline a deterministic, repeatable batch.

The job mix covers lightweight lint/format jobs, small-to-large builds, test
suites, security scans, and three intentional-OOM jobs (`oom-xsmall`,
`oom-small`, `oom-medium`) that grow memory until killed, designed to probe
each allocation policy's memory-sizing behaviour.

See `.gitlab-ci.yml` for the job definitions. Pipelines are triggered in
controlled batches by `experiments/run_waves.sh` in the repository root.

---

*Declaration: Developed with the assistance of generative AI under the author's direction; all outputs reviewed and validated by the author.*
