"""CI mirror selection preserves the runner's existing trust boundary."""
import pytest

from scripts.configure_ci_ubuntu_mirror import main, prefer_https_archive

DEFAULT = ('http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n'
           'https://archive.ubuntu.com/ubuntu/\tpriority:2\n'
           'https://security.ubuntu.com/ubuntu/\tpriority:3\n')


def test_ci_mirror_only_swaps_priorities_and_is_idempotent():
    result = prefer_https_archive(DEFAULT)
    assert result == DEFAULT.replace('priority:1', 'priority:temporary').replace(
        'priority:2', 'priority:1').replace('priority:temporary', 'priority:2')
    assert {row.split()[0] for row in result.splitlines()} == {
        row.split()[0] for row in DEFAULT.splitlines()}
    assert prefer_https_archive(result) == result


@pytest.mark.parametrize('invalid', [
    DEFAULT + DEFAULT.splitlines()[0] + '\n',
    DEFAULT.replace('https://archive.ubuntu.com/', 'https://untrusted.invalid/'),
    DEFAULT.replace('priority:3', 'priority:1'),
    '',
])
def test_ci_mirror_rejects_unknown_duplicate_or_inconsistent_configuration(invalid):
    with pytest.raises(ValueError, match='CI_APT_MIRROR_LAYOUT_CHANGED'):
        prefer_https_archive(invalid)


def test_ci_mirror_cli_refuses_non_ci_context_before_reading_system_files(monkeypatch, capsys):
    monkeypatch.delenv('GITHUB_ACTIONS', raising=False)
    assert main() == 2
    assert capsys.readouterr().err.strip() == 'CI_APT_MIRROR_REQUIRES_GITHUB_LINUX_ROOT'


def _github_linux_root(monkeypatch):
    import scripts.configure_ci_ubuntu_mirror as module
    monkeypatch.setattr(module.sys,'platform','linux')
    monkeypatch.setenv('GITHUB_ACTIONS','true')
    monkeypatch.setenv('RUNNER_OS','Linux')
    monkeypatch.setattr(module.os,'geteuid',lambda:0)
    monkeypatch.setattr(module.platform,'freedesktop_os_release',lambda:{'ID':'ubuntu','VERSION_ID':'24.04'})
    return module


def test_ci_mirror_missing_optional_list_preserves_vendor_sources(monkeypatch,capsys):
    module=_github_linux_root(monkeypatch)
    class MissingList:
        def read_text(self):raise FileNotFoundError('optional mirror list absent')
        def write_text(self,value):raise AssertionError('must never create mirror configuration')
    monkeypatch.setattr(module,'Path',lambda _:MissingList())
    assert module.main()==0
    assert 'repositories left unchanged' in capsys.readouterr().out


@pytest.mark.parametrize('error',[PermissionError('denied'),ValueError('malformed')])
def test_ci_mirror_other_errors_still_block_without_writes(monkeypatch,capsys,error):
    module=_github_linux_root(monkeypatch)
    class UnreadableList:
        def read_text(self):raise error
        def write_text(self,value):raise AssertionError('must not write on failure')
    monkeypatch.setattr(module,'Path',lambda _:UnreadableList())
    assert module.main()==2
    assert 'CI_APT_MIRROR_CONFIGURATION_BLOCKED' in capsys.readouterr().err


def test_ci_mirror_existing_malformed_list_still_blocks(monkeypatch,capsys):
    module=_github_linux_root(monkeypatch)
    class MalformedList:
        def read_text(self):return DEFAULT+'https://untrusted.invalid/ priority:4\n'
        def write_text(self,value):raise AssertionError('must not modify unknown mirror configuration')
    monkeypatch.setattr(module,'Path',lambda _:MalformedList())
    assert module.main()==2
    assert 'ValueError' in capsys.readouterr().err


def test_ci_mirror_layout_diagnostics_strip_credentials_query_and_arbitrary_fields():
    from scripts.configure_ci_ubuntu_mirror import safe_layout_summary
    result=safe_layout_summary('https://user:secret@archive.ubuntu.com/ubuntu/?token=secret#secret priority:1 secret\n')
    assert result==[{'feed':'https://archive.ubuntu.com/ubuntu/','fields':['priority:1','<redacted>']}]
    assert 'secret' not in str(result)


def test_ci_mirror_layout_diagnostics_handle_malformed_uris_without_printing_input():
    from scripts.configure_ci_ubuntu_mirror import safe_layout_summary
    assert safe_layout_summary('http://[broken priority:1')[0]['feed']=='<unrecognized>'


def test_ci_mirror_layout_diagnostics_redact_unknown_hosts_and_nonstandard_paths():
    from scripts.configure_ci_ubuntu_mirror import safe_layout_summary
    assert safe_layout_summary('https://secret.invalid/secret priority:1')[0]['feed']=='<unrecognized>'
    assert safe_layout_summary('https://archive.ubuntu.com/secret priority:1')[0]['feed']=='https://archive.ubuntu.com/<redacted>'


AWS_DEFAULT=DEFAULT.replace('http://azure.archive.ubuntu.com/ubuntu/','http://us-east-2.ec2.archive.ubuntu.com/ubuntu/')


@pytest.mark.parametrize('source', [
    AWS_DEFAULT,
    AWS_DEFAULT.replace('us-east-2', 'us-east-1'),
    AWS_DEFAULT.replace('us-east-2', 'us-west-2'),
    '\n'+'\n'.join(reversed(AWS_DEFAULT.replace('\t','   ').splitlines()))+'\n\n',
])
def test_ci_mirror_aws_prefers_existing_archive_and_preserves_other_bytes(source):
    expected=source.replace('priority:1','priority:temporary').replace(
        'priority:2','priority:1').replace('priority:temporary','priority:2')
    result=prefer_https_archive(source)
    assert result==expected
    assert {line.split()[0] for line in result.splitlines() if line.strip()}=={
        line.split()[0] for line in source.splitlines() if line.strip()}
    assert prefer_https_archive(result)==result


def test_ci_mirror_aws_cli_writes_only_preference_once(monkeypatch,capsys):
    module=_github_linux_root(monkeypatch)
    class RegionalList:
        text=AWS_DEFAULT
        writes=[]
        def read_text(self):return self.text
        def write_text(self,value):
            self.writes.append(value)
            self.text=value
    mirror=RegionalList()
    monkeypatch.setattr(module,'Path',lambda _:mirror)
    assert module.main()==0
    assert mirror.writes==[prefer_https_archive(AWS_DEFAULT)]
    assert 'existing repositories and signing keys preserved' in capsys.readouterr().out
    assert module.main()==0
    assert len(mirror.writes)==1


@pytest.mark.parametrize('source', [
    AWS_DEFAULT.replace('us-east-2','unreviewed-region'),
    AWS_DEFAULT.replace('ec2.archive.ubuntu.com', 'ec2.archive.ubuntu.com.invalid'),
    AWS_DEFAULT.replace('https://archive.ubuntu.com/','https://untrusted.invalid/'),
    AWS_DEFAULT+AWS_DEFAULT.splitlines()[0]+'\n',
    AWS_DEFAULT.replace('priority:3','priority:1'),
])
def test_ci_mirror_invalid_regional_layout_still_requires_review(source):
    with pytest.raises(ValueError,match='CI_APT_MIRROR_LAYOUT_CHANGED'):
        prefer_https_archive(source)
