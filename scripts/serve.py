"""Run the single-worker application with its compiled web client."""
import argparse
import os
import sys
from pathlib import Path
import uvicorn
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--with-sample-data', action='store_true', help='Select the bundled demo profile and UI')
    if parser.parse_args().with_sample_data:
        os.environ.setdefault('RAGOPS_DOMAIN_PROFILE', 'data/domain_profile.json')
        os.environ['RAGOPS_SAMPLE_DATA'] = 'true'
    uvicorn.run('app.main:app', host=os.getenv('HOST', '127.0.0.1'), port=int(os.getenv('PORT', '8000')), workers=1)
