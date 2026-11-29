"""Deterministic synthetic scale test. No network requests are made."""
from pathlib import Path
import json, sys, time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import sycophancy_search.browser_compatibility as bc
urls=[f'https://domain{i%250}.example/citation/{i}' for i in range(10000)]
original=bc._http_check
bc._http_check=lambda url,*args,**kwargs:{'http_status':200,'http_state':'reachable','final_url':url,'elapsed_ms':0}
try:
 t=time.perf_counter()
 rows=bc.tier1(urls,{f'domain{i}.example' for i in range(250)},concurrency=100,timeout=1,max_redirects=3,max_bytes=1024)
 tier1_s=time.perf_counter()-t
 t=time.perf_counter(); sample=bc.browser_sample(rows,1,True); sample_s=time.perf_counter()-t
finally: bc._http_check=original
report={'test_type':'synthetic_mocked_http_no_network','input_urls':len(urls),'unique_domains':250,'tier1_rows':len(rows),'tier1_mocked_elapsed_seconds':round(tier1_s,4),'browser_sample_urls':len(sample),'sampling_elapsed_seconds':round(sample_s,4),'expected_sample_count':250,'passed':len(rows)==10000 and len(sample)==250,'limitations':['HTTP requests were mocked; this is not external network throughput.','Browser engine execution was not run for 10,000 URLs; domain sampling is a workload-reduction strategy.']}
(ROOT/'reports/validation_1_5/scale_synthetic_10000.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
