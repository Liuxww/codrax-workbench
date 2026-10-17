# Internal integration entry

Codrax Workbench is the sole product entry. The standalone analysis CLI, IssueCard API, Provider V2 controller and Python root-analysis pipeline are retired.

- [Linux deployment](deploy/workbench-linux/README.md)
- [Version acquisition adapter](docs/workbench-internal-version-adapter-guide.md)
- [local_tools contract](docs/local-tools-contract.md)
- [Current implementation](docs/architecture-implementation.md)
- [Architecture and P5/P6 knowledge evolution](docs/architecture-v1/README.md)
- [Source research](docs/source-workspace-research.md)

P5/P6 research, evidence verification, capability packages, independent acceptance and approval/release gates remain supported. This does not revive the early Provider-controlled analysis API.

Python owns input, orchestration, controlled tools, persistence and reports. C++ owns migrated computation. Follow AGENTS.md; do not replace native decisions with Python rules.
