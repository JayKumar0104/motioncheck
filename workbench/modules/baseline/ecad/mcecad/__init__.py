"""MotionCheck ECAD: PCB-to-enclosure mechanical verification for KiCad boards and STEP enclosure assemblies.

Standalone package. It reads a KiCad ``.kicad_pcb`` without KiCad installed, reads STEP through OpenCASCADE (OCP), registers
the board in the enclosure frame, and runs mechanical integration checks whose verdicts follow MotionCheck's rules:
PASS only with proof, FAIL only with a reproducible violation, INCONCLUSIVE for everything unproven, and setup or internal
errors never count as success.
"""

__version__ = "1.0.0"
TOOL = "motioncheck-ecad"
