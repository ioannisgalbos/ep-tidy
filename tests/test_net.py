"""CA certificate bundle lookup for HTTPS (tidy_ep.net), needed by the frozen macOS .app."""
import os
import shutil
import ssl
import sys
import tempfile
import types
import unittest
from unittest import mock

from tidy_ep import net


class CaBundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tidy-ep-net-")
        self.env = os.path.join(self.tmp, "env.pem")
        self.certifi = os.path.join(self.tmp, "certifi.pem")
        self.default = os.path.join(self.tmp, "default.pem")
        self.system = os.path.join(self.tmp, "system.pem")
        for p in (self.env, self.certifi, self.default, self.system):
            with open(p, "w") as fh:
                fh.write("-----BEGIN CERTIFICATE-----\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def resolve(self, env=None, certifi=None, default=None, system=()):
        mod = types.ModuleType("certifi")
        if certifi is None:
            mods = {"certifi": None}          # import certifi -> ImportError
        else:
            mod.where = lambda: certifi
            mods = {"certifi": mod}
        paths = ssl.DefaultVerifyPaths(default or "", "", "", "", "", "")
        environ = {} if env is None else {"SSL_CERT_FILE": env}
        with mock.patch.dict(sys.modules, mods), mock.patch.dict(os.environ, environ), \
                mock.patch.object(ssl, "get_default_verify_paths", return_value=paths), \
                mock.patch.object(net, "SYSTEM_CA_BUNDLES", tuple(system)):
            if env is None:
                os.environ.pop("SSL_CERT_FILE", None)
            return net.ca_bundle_path()

    def test_order(self):
        s = (self.system,)
        self.assertEqual(self.resolve(self.env, self.certifi, self.default, s), self.env)
        self.assertEqual(self.resolve(None, self.certifi, self.default, s), self.certifi)
        self.assertEqual(self.resolve(None, None, self.default, s), self.default)
        self.assertEqual(self.resolve(None, None, None, s), self.system)

    def test_missing_files_are_skipped(self):
        missing = os.path.join(self.tmp, "runner", "hostedtoolcache", "cert.pem")
        empty = os.path.join(self.tmp, "empty.pem")
        open(empty, "w").close()
        # the build runner's CA path compiled into OpenSSL does not exist on the user's Mac
        self.assertEqual(self.resolve(missing, missing, missing, (missing, empty, self.system)), self.system)
        self.assertEqual(self.resolve(missing, None, missing, (self.system,)), self.system)
        self.assertIsNone(self.resolve(missing, missing, missing, (missing,)))

    def test_broken_certifi_is_ignored(self):
        mod = types.ModuleType("certifi")
        def boom():
            raise RuntimeError("no bundle")
        mod.where = boom
        with mock.patch.dict(sys.modules, {"certifi": mod}), \
                mock.patch.object(net, "SYSTEM_CA_BUNDLES", (self.system,)):
            paths = ssl.DefaultVerifyPaths("", "", "", "", "", "")
            with mock.patch.object(ssl, "get_default_verify_paths", return_value=paths), \
                    mock.patch.dict(os.environ, {}):
                os.environ.pop("SSL_CERT_FILE", None)
                self.assertEqual(net.ca_bundle_path(), self.system)

    def test_ssl_context_verifies(self):
        with mock.patch.object(net, "ca_bundle_path", return_value=None):
            ctx = net.ssl_context()
        self.assertIsInstance(ctx, ssl.SSLContext)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)
        with mock.patch.object(net, "ca_bundle_path", return_value="/nonexistent/cacert.pem"):
            self.assertEqual(net.ssl_context().verify_mode, ssl.CERT_REQUIRED)

    def test_real_lookup_finds_something_usable(self):
        ca = net.ca_bundle_path()
        if ca is not None:
            self.assertTrue(os.path.isfile(ca))
        self.assertEqual(net.ssl_context().verify_mode, ssl.CERT_REQUIRED)

    def test_use_ca_bundle_env(self):
        with mock.patch.object(net, "ca_bundle_path", return_value=self.system), mock.patch.dict(os.environ, {}):
            os.environ.pop("SSL_CERT_FILE", None)
            self.assertEqual(net.use_ca_bundle_env(), self.system)
            self.assertEqual(os.environ["SSL_CERT_FILE"], self.system)
        with mock.patch.object(net, "ca_bundle_path", return_value=self.system), \
                mock.patch.dict(os.environ, {"SSL_CERT_FILE": self.env}):
            net.use_ca_bundle_env()
            self.assertEqual(os.environ["SSL_CERT_FILE"], self.env, "an explicit setting is kept")
        with mock.patch.object(net, "ca_bundle_path", return_value=None), mock.patch.dict(os.environ, {}):
            os.environ.pop("SSL_CERT_FILE", None)
            self.assertIsNone(net.use_ca_bundle_env())
            self.assertNotIn("SSL_CERT_FILE", os.environ)


if __name__ == "__main__":
    unittest.main()
