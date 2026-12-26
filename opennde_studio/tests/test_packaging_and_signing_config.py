"""Configuration & compliance tests for Windows packaging hardening and Authenticode code signing."""

from __future__ import annotations

from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = STUDIO_ROOT.parent


def test_pyinstaller_spec_disables_upx_and_embeds_pe_metadata() -> None:
    spec_text = (STUDIO_ROOT / "build_windows.spec").read_text(encoding="utf-8")
    assert "upx=True" not in spec_text
    assert spec_text.count("upx=False") >= 2
    assert 'StringStruct("ProductName", "OpenNDE Studio")' in spec_text
    assert 'StringStruct("OriginalFilename", "OpenNDE_Studio.exe")' in spec_text
    assert "version=WIN_VERSION_INFO" in spec_text
    assert "resources/palettes" in spec_text


def test_inno_setup_script_has_consistent_pe_metadata_and_conditional_signtool() -> None:
    iss_text = (STUDIO_ROOT / "installer" / "opennde_studio.iss").read_text(encoding="utf-8")
    assert "VersionInfoProductName={#MyAppName}" in iss_text
    assert "VersionInfoCompany={#MyAppPublisher}" in iss_text
    assert "VersionInfoVersion={#MyAppVersion}.0" in iss_text
    assert "PrivilegesRequired=lowest" in iss_text
    assert "PrivilegesRequiredOverridesAllowed=dialog" in iss_text
    assert "#ifdef SIGNTOOL" in iss_text
    assert "SignTool=signtool" in iss_text
    assert "SignedUninstaller=yes" in iss_text


def test_local_signing_script_enforces_authenticode_and_rfc3161_timestamp() -> None:
    ps1_text = (STUDIO_ROOT / "scripts" / "sign_windows.ps1").read_text(encoding="utf-8")
    assert "verify /pa /v" in ps1_text
    assert "The signature is timestamped:" in ps1_text
    assert "SHA256SUMS.txt" in ps1_text
    assert "/DSIGNTOOL" in ps1_text


def test_windows_workflow_supports_all_signing_providers_and_slsa_attestation() -> None:
    wf_path = REPO_ROOT / ".github" / "workflows" / "build-windows.yml"
    wf_text = wf_path.read_text(encoding="utf-8")
    assert "id-token: write" in wf_text
    assert "attestations: write" in wf_text
    assert "vars.SIGNING_PROVIDER == 'azure_keyvault'" in wf_text
    assert "vars.SIGNING_PROVIDER == 'esigner'" in wf_text
    assert "vars.SIGNING_PROVIDER == 'signpath'" in wf_text
    assert "signpath/github-action-submit-signing-request@v3" in wf_text
    assert "actions/attest-build-provenance@v2" in wf_text
    assert "-VerifyOnly" in wf_text

    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        return
    parsed = yaml.safe_load(wf_text)
    assert isinstance(parsed, dict)
    assert "jobs" in parsed and "test-and-package-windows" in parsed["jobs"]


def test_code_signing_policy_meets_signpath_requirements() -> None:
    policy_text = (REPO_ROOT / "CODE_SIGNING.md").read_text(encoding="utf-8")
    assert (
        "This program will not transfer any information to other networked systems "
        "unless specifically requested by the user or the person installing or operating it."
    ) in policy_text
    assert "signpath.org/open-source" in policy_text
    assert "wdsi/filesubmission" in policy_text
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "CODE_SIGNING.md" in readme_text
