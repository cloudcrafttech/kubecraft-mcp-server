"""The public build ships no license secret and reports Community edition."""


def test_no_signing_secret_in_module():
    from kubecraft_mcp import licensing
    assert not hasattr(licensing, "_SIGNING_SECRET")


def test_community_edition_when_no_provider():
    from kubecraft_mcp import licensing
    licensing.set_license_provider(None)
    text = licensing.get_license_info_text()
    assert "Community" in text
    info = licensing.validate_or_create()
    assert info.license_type == "community"


def test_register_license_community_stub():
    from kubecraft_mcp import licensing
    licensing.set_license_provider(None)
    out = licensing.register_license("user@example.com")
    assert "Community" in out
    bad = licensing.register_license("not-an-email")
    assert "Invalid Email" in bad


def test_enterprise_status_text_is_licensed():
    from kubecraft_mcp import licensing
    assert licensing.LicenseInfo(True, "enterprise", 365, "Enterprise").status_text() == "[LICENSED]"
    assert licensing.LicenseInfo(True, "paid", 300, "Paid").status_text() == "[LICENSED]"


def test_provider_delegation():
    from kubecraft_mcp import licensing

    class FakeProvider:
        def validate_or_create(self):
            return licensing.LicenseInfo(True, "paid", 300, "Paid license active")

        def get_license_info_text(self):
            return "PRO-INFO"

        def register_license(self, email, license_key=None):
            return "PRO-REGISTER"

    licensing.set_license_provider(FakeProvider())
    try:
        assert licensing.validate_or_create().license_type == "paid"
        assert licensing.get_license_info_text() == "PRO-INFO"
        assert licensing.register_license("a@b.com") == "PRO-REGISTER"
    finally:
        licensing.set_license_provider(None)
