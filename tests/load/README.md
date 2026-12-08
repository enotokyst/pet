# Locust

Install `pip install -r requirements/load.txt`. Use a disposable deployment and an external JSON file containing distinct confirmed accounts, one per virtual user. Set `LOAD_ACCOUNTS_FILE` to that file and `PRESENTAI_LOAD_TEST=1`.

```shell
python -m locust -f tests/load/locustfile.py --headless -u 2 -r 1 -t 30s --host http://127.0.0.1:8001 --csv artifacts/load
```

The account queue is process-local: distributed workers need disjoint account files. Generated files and accounts are not automatically deleted. See [limitations and setup](../system/README.md). Load tests are not part of the default CI, and no performance capacity is claimed from functional test results.
