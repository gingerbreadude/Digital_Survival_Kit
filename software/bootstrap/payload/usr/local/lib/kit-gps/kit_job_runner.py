import json
from pathlib import Path
import runpy
import sys
import time
from contextlib import closing

LIB=Path("/usr/local/lib/kit-gps")
kind=sys.argv[1]
args=json.loads(sys.argv[2])
result=None
try:
 if kind=="map":
  module=runpy.run_path(str(LIB/"map-admin.py"),run_name="kit_worker")
  module["update"](args["map"],args["build"])
  result=module["status"]
 elif kind in ("region","topos"):
  module=runpy.run_path(str(LIB/"kit_regions.py"),run_name="kit_worker")
  module["create_region" if kind=="region" else "download_topos"](args)
  result=module["job"]
 elif kind=="library":
  module=runpy.run_path("/usr/local/bin/kit_library_download.py",run_name="kit_worker")
  module["install_archive"](args["category"],args["filename"])
  result=module["status"]
 elif kind=="video":
  module=runpy.run_path(str(LIB/"kit-video.py"),run_name="kit_worker")
  with closing(module["db"]()) as db:
   source=db.execute("SELECT * FROM sources WHERE id=?",(args["id"],)).fetchone()
  if source is None:raise ValueError("This video source was removed.")
  if not module["sync"](source):raise ValueError("The source is busy.")
  while module["busy"].locked():time.sleep(.2)
  with closing(module["db"]()) as db:
   source=db.execute("SELECT * FROM sources WHERE id=?",(args["id"],)).fetchone()
  result={"state":"Ready" if source["status"].startswith("Sync complete.") else "Failed","detail":source["status"]}
 else:raise ValueError("Unsupported job type.")
 print("RESULT "+result["detail"],flush=True)
 sys.exit(0 if result["state"]=="Ready" else 1)
except Exception as error:
 print("RESULT "+str(error),flush=True)
 sys.exit(1)

