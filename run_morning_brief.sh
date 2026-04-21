#!/bin/bash
# run_morning_brief.sh — Morning Brief runner using the project venv
# Usage:
#   ./run_morning_brief.sh              # Full run (collect + curate + generate)
#   ./run_morning_brief.sh --collect-only   # RSS + curation only
#   ./run_morning_brief.sh --dry-run        # Test run, no DB writes
#   ./run_morning_brief.sh --no-leaders     # Skip thought leader scanning (faster)

# Navigate to agent_system directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Use the project venv Python
PYTHON="$SCRIPT_DIR/venv/bin/python3"

if [ ! -f "$PYTHON" ]; then
    echo "❌ venv Python not found at: $PYTHON"
    echo "   Run: python3 -m venv venv && venv/bin/pip install -r requirements.txt"
    exit 1
fi

echo "✅ Using: $PYTHON"
echo "📁 Working dir: $SCRIPT_DIR"
echo ""

"$PYTHON" morning_brief.py "$@"
