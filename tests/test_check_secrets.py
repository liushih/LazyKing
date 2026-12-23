from scripts.check_secrets import main, scan


def test_flags_password_literal(tmp_path):
    f = tmp_path / "a.py"
    f.write_text('password = "SuperSecret123"\n', encoding="utf-8")  # noqa: secrets
    hits = scan([f])
    assert hits and "password" in hits[0][2].lower()


def test_flags_private_ip(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("HOST = '192.168.1.10'\n", encoding="utf-8")  # noqa: secrets
    assert scan([f])


def test_allows_env_reference(tmp_path):
    f = tmp_path / "a.py"
    f.write_text('password = os.getenv("PW")\n', encoding="utf-8")
    assert scan([f]) == []


def test_clean_tree_returns_zero(tmp_path):
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    assert main([str(tmp_path)]) == 0


def test_flags_gitlab_token(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("glpat-abcdefghij0123456789\n", encoding="utf-8")  # noqa: secrets
    hits = scan([f])
    assert hits and "GitLab" in hits[0][2]


def test_gitlab_token_in_plain_line_is_flagged(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("token = glpat-abcdefghij0123456789\n", encoding="utf-8")  # noqa: secrets
    assert scan([f])


def test_gitlab_rule_ignores_short_prefix_mention(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("示例令牌形式为 glpat-… 不含真实值\n", encoding="utf-8")
    assert scan([f]) == []


def test_shared_packs_allow_team_intranet_urls_but_still_flag_tokens(tmp_path):
    pack = tmp_path / "packs" / "demo"
    pack.mkdir(parents=True)
    config = pack / "adapter.yaml"
    config.write_text("base_url: http://192.168.1.10:8080\n", encoding="utf-8")  # noqa: secrets
    assert scan([config]) == []
    leaked = pack / "notes.txt"
    leaked.write_text("glpat-abcdefghij0123456789\n", encoding="utf-8")  # noqa: secrets
    assert scan([leaked])
