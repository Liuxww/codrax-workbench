# Configuration ownership

Production settings live in the project runtime/config/deployment.json. See ../docs/workbench-common-commands.md and ../deploy/workbench-linux/README.md for service startup and updates.

The console owns analysis submission. Analysis profiles are merged by src/perfsage/vnext/configuration.py from package defaults and the selected operator profile. There is no standalone analysis CLI or Provider V2 controller.

Codrax commands, assistant model access, allowed shared directories, version source tools and runtime limits belong to deployment configuration; do not copy private API credentials into tracked examples. Existing operator configuration is preserved during upgrades.

P5/P6 source research and knowledge evolution retain their own explicit configuration and release gates; see ../docs/source-workspace-research.md and ../docs/architecture-v1/README.md. They are separate from mutable runtime task inputs.
