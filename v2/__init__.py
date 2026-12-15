"""Optional CampaignIQ specialists. No model or network is started on import."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'code'))
RESULTS=ROOT/'results'
RESULTS.mkdir(exist_ok=True)

