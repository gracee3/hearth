"""Independent instance of the reviewed WAN plumbing; never mutates browser globals."""
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location('hearth_manual_plumbing', Path(__file__).with_name('isolation.py'))
network = importlib.util.module_from_spec(spec)
spec.loader.exec_module(network)
network.NS = 'hearth-manual-wifi'
network.HOST = 'hm-wifi-host'
network.SOURCE = '169.254.232.2'
network.TABLE = network.PREF = '10424'
network.RUNTIME = Path('/run/hearth-captive/manual')
network.MARKER = network.RUNTIME / 'namespace-owned'
network.NFT_TABLE = 'hearth_manual'
network.TAG = 'hearth-manual-owned'
network.JOB_UNIT = 'hearth-manual-proxy.service'
network.VERIFY_UNIT = 'hearth-manual-verify.service'
network.LINK_SUBNET = '169.254.232.0/30'
network.HOST_ADDRESS = '169.254.232.1'
PORT = 1081
