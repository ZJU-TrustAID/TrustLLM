from trustllm_hub.install_progress import InstallJob


def test_progress_is_per_launch_and_per_download(tmp_path):
    path = tmp_path / "kit.log"
    path.write_text("old launch\n")
    job = InstallJob(path)
    with path.open("a") as log:
        log.write("Receiving objects: 63% (12/19)\r")
        log.flush()
        assert job.snapshot()["percent"] == 63
        log.write("[hub-stage] 3\n[hub-stage] 4\nDownloading torch.whl (20 MB)\n10/20 MB 5 MB/s\r")
        log.flush()
        assert job.snapshot()["percent"] == 50
        log.write("Downloading test.whl (10 MB)\n")
        log.flush()
        assert job.snapshot()["percent"] is None
        log.write("Authorization: Bearer sensitive\nhttps://user:sensitive@example.org/a?key=sensitive\n")
    job.run(lambda: None)
    with path.open("a") as log:
        log.write("later output\n")
    assert job.snapshot()["step"] == 4
    assert "sensitive" not in str(job.snapshot())
    assert all(text not in job.logs() for text in ("sensitive", "old launch", "later output"))
