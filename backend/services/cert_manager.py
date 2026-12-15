import os
import json
import ssl
import hashlib
import datetime
import subprocess
import logging
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger("ffmpeg_gui.cert_manager")

DEFAULT_CERTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../data/certs/live"))

class CertificateManager:
    def __init__(self, certs_dir: Optional[str] = None):
        self.certs_dir = certs_dir or DEFAULT_CERTS_DIR
        self.fullchain_path = os.path.join(self.certs_dir, "fullchain.pem")
        self.privkey_path = os.path.join(self.certs_dir, "privkey.pem")
        self.metadata_path = os.path.join(self.certs_dir, "metadata.json")
        self._ensure_dir()

    def _ensure_dir(self):
        os.makedirs(self.certs_dir, mode=0o700, exist_ok=True)

    def get_cert_status(self) -> Dict[str, Any]:
        """Evaluates active certificate status in self.certs_dir."""
        if not os.path.exists(self.fullchain_path) or not os.path.exists(self.privkey_path):
            return {
                "status": "missing",
                "valid": False,
                "days_remaining": 0,
                "domain": None,
                "issuer": None,
                "expires_at": None,
                "mode": "disabled",
                "error": "No SSL certificate or private key found in storage."
            }

        try:
            # Parse cert details using openssl or ssl module
            cmd = ["openssl", "x509", "-in", self.fullchain_path, "-noout", "-dates", "-subject", "-issuer"]
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            output = res.stdout

            details = {}
            for line in output.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    details[k.strip().lower()] = v.strip()

            not_after_str = details.get("notafter")
            subject_str = details.get("subject", "")
            issuer_str = details.get("issuer", "")

            # Extract CN or domain from subject
            domain = None
            if "CN" in subject_str:
                for part in subject_str.split("/"):
                    if part.startswith("CN=") or part.startswith("CN ="):
                        domain = part.split("=", 1)[1].strip()
                        break

            # Parse expiration date
            # OpenSSL notAfter format e.g. "Jul 24 12:00:00 2026 GMT"
            expires_at_dt = None
            if not_after_str:
                try:
                    expires_at_dt = datetime.datetime.strptime(not_after_str, "%b %d %H:%M:%S %Y GMT").replace(tzinfo=datetime.timezone.utc)
                except ValueError:
                    pass

            if not expires_at_dt:
                # Fallback via ssl module
                cert_dict = ssl._ssl._test_decode_cert(self.fullchain_path)
                not_after_str = cert_dict.get("notAfter")
                if not_after_str:
                    expires_at_dt = datetime.datetime.strptime(not_after_str, "%b %d %H:%M:%S %Y GMT").replace(tzinfo=datetime.timezone.utc)

            now_dt = datetime.datetime.now(datetime.timezone.utc)
            if expires_at_dt:
                days_remaining = (expires_at_dt - now_dt).days
                expires_at_iso = expires_at_dt.isoformat()
            else:
                days_remaining = 0
                expires_at_iso = None

            # Determine status badge
            if days_remaining <= 0:
                status_code = "expired"
                is_valid = False
            elif days_remaining < 15:
                status_code = "critical"
                is_valid = True
            elif days_remaining <= 30:
                status_code = "warning"
                is_valid = True
            else:
                status_code = "valid"
                is_valid = True

            # Read mode from metadata if present
            mode = "custom"
            if os.path.exists(self.metadata_path):
                try:
                    with open(self.metadata_path, "r") as f:
                        meta = json.load(f)
                        mode = meta.get("mode", "custom")
                except Exception:
                    pass

            return {
                "status": status_code,
                "valid": is_valid,
                "days_remaining": days_remaining,
                "domain": domain or "localhost",
                "issuer": issuer_str or "Unknown",
                "expires_at": expires_at_iso,
                "mode": mode,
                "error": None
            }
        except Exception as e:
            logger.error(f"Error parsing SSL certificate status: {e}")
            return {
                "status": "error",
                "valid": False,
                "days_remaining": 0,
                "domain": None,
                "issuer": None,
                "expires_at": None,
                "mode": "disabled",
                "error": f"Failed to parse SSL certificate: {str(e)}"
            }

    def validate_keypair(self, cert_pem_bytes: bytes, key_pem_bytes: bytes) -> Tuple[bool, Optional[str]]:
        """Verifies cryptographic matching of certificate and private key (RSA and ECDSA)."""
        tmp_cert = os.path.join(self.certs_dir, ".tmp_cert.pem")
        tmp_key = os.path.join(self.certs_dir, ".tmp_key.pem")

        try:
            with open(tmp_cert, "wb") as f:
                f.write(cert_pem_bytes)
            with open(tmp_key, "wb") as f:
                f.write(key_pem_bytes)

            # Primary: compare SPKI public key (works uniformly for RSA & ECDSA P-256/P-384)
            res_cert_pub = subprocess.run(
                ["openssl", "x509", "-in", tmp_cert, "-noout", "-pubkey"],
                capture_output=True, text=True
            )
            if res_cert_pub.returncode != 0:
                return False, f"Invalid certificate format: {res_cert_pub.stderr.strip()}"

            res_key_pub = subprocess.run(
                ["openssl", "pkey", "-in", tmp_key, "-pubout"],
                capture_output=True, text=True
            )
            if res_key_pub.returncode == 0:
                if res_cert_pub.stdout.strip() != res_key_pub.stdout.strip():
                    return False, "Certificate and private key do not match (public key mismatch)."
                return True, None

            # Fallback for legacy OpenSSL / RSA-only key representations
            res_cert_mod = subprocess.run(
                ["openssl", "x509", "-in", tmp_cert, "-noout", "-modulus"],
                capture_output=True, text=True
            )
            res_key_mod = subprocess.run(
                ["openssl", "rsa", "-in", tmp_key, "-noout", "-modulus"],
                capture_output=True, text=True
            )
            if res_key_mod.returncode != 0:
                return False, f"Invalid private key format: {res_key_pub.stderr.strip()}"
            if res_cert_mod.returncode != 0 or res_cert_mod.stdout.strip() != res_key_mod.stdout.strip():
                return False, "Certificate and private key do not match (modulus mismatch)."
            return True, None
        except Exception as e:
            return False, f"Error validating keypair: {str(e)}"
        finally:
            if os.path.exists(tmp_cert):
                try: os.remove(tmp_cert)
                except Exception: pass
            if os.path.exists(tmp_key):
                try: os.remove(tmp_key)
                except Exception: pass

    def get_cert_fingerprint_sha256(self) -> Optional[str]:
        """Returns lowercase SHA-256 hex digest of fullchain.pem bytes, or None if missing."""
        if not os.path.exists(self.fullchain_path):
            return None
        try:
            with open(self.fullchain_path, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        except Exception:
            return None

    def read_cert_pair_pem(self) -> Optional[Tuple[bytes, bytes]]:
        """Reads (fullchain_pem_bytes, privkey_pem_bytes) if both exist on disk."""
        if not os.path.exists(self.fullchain_path) or not os.path.exists(self.privkey_path):
            return None
        try:
            with open(self.fullchain_path, "rb") as f_cert:
                cert_bytes = f_cert.read()
            with open(self.privkey_path, "rb") as f_key:
                key_bytes = f_key.read()
            if not cert_bytes or not key_bytes:
                return None
            return cert_bytes, key_bytes
        except Exception as e:
            logger.error(f"Failed reading SSL certificate pair: {e}")
            return None

    def save_custom_cert(
        self,
        cert_pem_bytes: bytes,
        key_pem_bytes: bytes,
        mode: str = "custom",
        extra_meta: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Validates and saves custom/replicated certificate and key to live SSOT storage."""
        is_valid, err = self.validate_keypair(cert_pem_bytes, key_pem_bytes)
        if not is_valid:
            return False, err

        try:
            with open(self.fullchain_path, "wb") as f:
                f.write(cert_pem_bytes)
            os.chmod(self.fullchain_path, 0o644)

            with open(self.privkey_path, "wb") as f:
                f.write(key_pem_bytes)
            os.chmod(self.privkey_path, 0o600)

            metadata: Dict[str, Any] = {}
            if os.path.exists(self.metadata_path):
                try:
                    with open(self.metadata_path, "r") as f_meta:
                        existing = json.load(f_meta)
                        if isinstance(existing, dict):
                            metadata.update(existing)
                except Exception:
                    pass

            metadata["mode"] = mode
            metadata["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            metadata["sha256"] = hashlib.sha256(cert_pem_bytes).hexdigest()
            if isinstance(extra_meta, dict):
                for k, v in extra_meta.items():
                    if v is not None:
                        metadata[k] = v

            with open(self.metadata_path, "w") as f:
                json.dump(metadata, f, indent=2)

            self.on_cert_renewed()
            return True, None
        except Exception as e:
            return False, f"Failed to save certificate files: {str(e)}"

    def renew_acme_certificate(self, domain: str, email: str, challenge_type: str = "http-01", log_info=None, log_error=None) -> Tuple[bool, str]:
        """Executes ACME Let's Encrypt certificate renewal via pure Python `acme` library."""
        def _info(msg: str):
            if log_info: log_info(msg)
            logger.info(msg)

        def _err(msg: str):
            if log_error: log_error(msg)
            logger.error(msg)

        if not domain or domain == "localhost" or not email:
            msg = "A valid public Domain Name (FQDN) and ACME contact email are required for Let's Encrypt renewal."
            _err(msg)
            return False, msg

        _info(f"Starting ACME Let's Encrypt renewal for domain '{domain}' via pure Python ACME v2 client...")

        try:
            import http.server
            import threading
            import josepy as jose
            from acme import client as acme_client
            from acme import messages, challenges, crypto_util
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import rsa

            # 1. Generate ACME Account Private Key & Domain Key
            account_key = jose.JWKRSA(key=rsa.generate_private_key(public_exponent=65537, key_size=2048))
            domain_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

            # 2. Generate CSR for requested domain
            csr_pem = crypto_util.make_csr(
                domain_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.TraditionalOpenSSL,
                    encryption_algorithm=serialization.NoEncryption()
                ),
                [domain]
            )

            # 3. Network Client Session
            net = acme_client.ClientNetwork(account_key, user_agent="FFmpeg-GUI-ACME/1.29.0")
            directory_url = "https://acme-v02.api.letsencrypt.org/directory"
            directory = acme_client.ClientV2.get_directory(directory_url, net)
            acme_c = acme_client.ClientV2(directory, net=net)

            # 4. Register Account with Let's Encrypt
            _info("Registering ACME account with Let's Encrypt...")
            acme_c.new_account(messages.NewRegistration.from_data(email=email, terms_of_service_agreed=True))

            # 5. Create Order with CSR
            _info(f"Creating ACME certificate order for '{domain}'...")
            orderr = acme_c.new_order(csr_pem)

            # 6. Extract HTTP-01 Challenge
            authz = orderr.authorizations[0]
            http_challenge = None
            for chall_body in authz.body.challenges:
                if isinstance(chall_body.chall, challenges.HTTP01):
                    http_challenge = chall_body
                    break

            if not http_challenge:
                msg = "Let's Encrypt server did not offer an HTTP-01 challenge."
                _err(msg)
                return False, msg

            response, validation = http_challenge.response_and_validation(account_key)
            token_str = http_challenge.chall.encode("token")

            # Register token in main app ACME_CHALLENGES dictionary
            try:
                from main import ACME_CHALLENGES
                ACME_CHALLENGES[token_str] = validation
                _info(f"Registered HTTP-01 challenge token '{token_str}' on web server...")
            except Exception as e:
                _info(f"Challenge token registration note: {e}")

            # Temporary port 80 listener if main server is running on another port
            temp_server = None
            class AcmePort80Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    if "/.well-known/acme-challenge/" in self.path:
                        t = self.path.split("/")[-1]
                        val = validation if t == token_str else None
                        if val:
                            self.send_response(200)
                            self.send_header("Content-Type", "text/plain")
                            self.end_headers()
                            self.wfile.write(val.encode("utf-8"))
                            return
                    self.send_response(404)
                    self.end_headers()

                def log_message(self, format, *args):
                    pass

            try:
                temp_server = http.server.HTTPServer(('0.0.0.0', 80), AcmePort80Handler)
                temp_thread = threading.Thread(target=temp_server.serve_forever, daemon=True)
                temp_thread.start()
                _info("Started temporary HTTP-01 challenge listener on TCP Port 80...")
            except Exception as e:
                _info(f"Port 80 temporary listener note: {e}")

            try:
                # 7. Answer Challenge
                _info("Answering ACME HTTP-01 challenge...")
                acme_c.answer_challenge(http_challenge, response)

                # 8. Poll Order Finalization
                _info("Polling ACME challenge validation status...")
                finalized_order = acme_c.poll_and_finalize(orderr)
            finally:
                if temp_server:
                    try:
                        temp_server.shutdown()
                        temp_server.server_close()
                        _info("Closed temporary Port 80 HTTP listener.")
                    except Exception:
                        pass

            cert_pem_bytes = finalized_order.fullchain_pem.encode("utf-8")
            key_pem_bytes = domain_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption()
            )

            # Save certificate & private key to SSOT storage
            saved, save_err = self.save_custom_cert(cert_pem_bytes, key_pem_bytes, mode="acme")
            if not saved:
                _err(f"Failed to save issued certificate: {save_err}")
                return False, f"Failed to save certificate: {save_err}"

            # Clean token
            try:
                from main import ACME_CHALLENGES
                ACME_CHALLENGES.pop(token_str, None)
            except Exception:
                pass

            _info(f"Certificate for '{domain}' successfully issued and saved!")
            return True, f"Certificate for '{domain}' successfully issued and imported via Let's Encrypt."

        except Exception as e:
            err_msg = f"Pure Python ACME protocol error: {str(e)}"
            _err(err_msg)
            return False, err_msg

    def on_cert_renewed(self):
        """Hook triggered after certificate update to notify downstream services."""
        logger.info("SSL Certificate updated. Dispatched on_cert_renewed event hook.")
