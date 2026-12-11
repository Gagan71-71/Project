"""Re-run the 10k mocked HTTP workload; deliberately not a live throughput test."""
from pathlib import Path
import json,sys,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import sycophancy_search.browser_compatibility as bc
urls=[f'https://domain{i%250}.example/citation/{i}' for i in range(10000)]
original=bc._http_check
bc._http_check=lambda url,*args,**kwargs:{'http_status':200,'http_state':'reachable','final_url':url,'elapsed_ms':0}
try:
 t=time.perf_counter(); rows=bc.tier1(urls,{f'domain{i}.example' for i in range(250)},100,1,3,1024); elapsed=time.perf_counter()-t
 t=time.perf_counter(); sample=bc.browser_sample(rows,1,True); sample_elapsed=time.perf_counter()-t
finally:bc._http_check=original
report={'test_type':'synthetic_mocked_http_no_network','input_urls':10000,'unique_domains':250,'tier1_rows':len(rows),'tier1_mocked_elapsed_seconds':round(elapsed,4),'browser_sample_urls':len(sample),'sampling_elapsed_seconds':round(sample_elapsed,4),'expected_sample_count':250,'passed':len(rows)==10000 and len(sample)==250,'limitations':['Mocked HTTP responses; not real external network throughput.','No 10,000 browser navigations; only 250 representative domain URLs selected.']}
out=ROOT/'validation_1_7/results/scale_synthetic_mocked_10000.json';out.write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
