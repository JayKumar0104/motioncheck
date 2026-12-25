# Examples

All designs are synthetic; every dimension is a declared test value. The Workbench's start screen opens the first six as working copies; the last
two are opened from the ECAD and the Printability page. The shipped files are never changed.

| example | files | shows |
|---|---|---|
| Designer | `workbench/app/examples/designer` | a module lowered into a bay hits a cable clip half-way; revision B passes |
| Quick example | `workbench/app/examples/quickstart`, `core/examples/quickstart` | a lid lifts off (PASS), a card is too thick for its slot (FAIL) |
| Sensor cartridge | `workbench/app/examples/cartridge`, `core/examples/cartridge` | both ends of a pull are clear, the middle is not; a borderline case that stays open |
| Hinged enclosure | `workbench/app/examples/phase10` | a door on a hinge, a lug that is only in the way in between, and what a wrong declaration does |
| Sensor pod | `workbench/app/examples/phase12/sensor_pod` | from an unconfigured STEP file to checks and a revised export |
| Field logger | `workbench/app/examples/phase13/field_logger` | five usual layout mistakes in an electronics enclosure, and a tolerance stack |
| Field sensor node | `workbench/modules/baseline/ecad/examples/original_node` | a KiCad board in its enclosure (ECAD page) |
| Sensor hub | `workbench/modules/baseline/printability/samples` | two revisions of a printed part (Printability page) |

Most folders have a README with the expected outcome; for the quick example it is in `workbench/app/docs/INSTALL.md` and `core/docs/INSTALL.md`, for
the sensor hub in `workbench/modules/baseline/printability/docs/VALIDATION.md`. (`phase10` and so on are only names of folders.)
