# Changelog

The two products have versions and change lists of their own:

- [core/CHANGELOG.md](core/CHANGELOG.md): motioncheck-core
- [workbench/CHANGELOG.md](workbench/CHANGELOG.md): MotionCheck Workbench

## Repository

### First version (core 0.1.4, Workbench 0.19.0-preview)

- MIT license.
- First tree that holds both products, their tests and everything that builds and checks them.
- One script for every check (`tools/ci_local.sh`), used by the hosted workflows; an exact list of the files; a search for private content.
- Installers and uninstallers for both products.
- Tests that needed private designs or the development record were replaced by synthetic ones or left out.
