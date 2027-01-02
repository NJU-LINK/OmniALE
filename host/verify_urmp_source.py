"""Verify two URMP selections without extracting or publishing the archive."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import tarfile

ARCHIVE = {
    "bytes": 12097672571,
    "md5": "8452b1a734fad6f3c10bd19940bc09b4",
}

EXPECTED_SHA256 = {
    "AuMix_12_Spring_vn_vn_vc.wav": "28043b76f28ab8170c9a5971ff2a86db43e8b37317d79365a8f846336dc5ee2e",
    "AuMix_14_Waltz_fl_fl_cl.wav": "6086574552170865093bd48445cce2d96cab582de2a44a82ff9872856af47336",
    "AuSep_1_fl_14_Waltz.wav": "83b1a65ff89a4a3a355a509553164c4ea7dabcbd317ebe6ff8d2a7a1154ccbdc",
    "AuSep_1_vn_12_Spring.wav": "1e5a34a0fe2a5f146edce73505b2812b420493042b0cf110893e473e4f8bc37e",
    "AuSep_2_fl_14_Waltz.wav": "3cebb5befe4217aca42b3bc00f47925aed8aad607b04ae0329e26f746af8a525",
    "AuSep_2_vn_12_Spring.wav": "8d8afaeb63745217b2f338e46b0ef0a64575ae904b7648f3896376253a6e5b83",
    "AuSep_3_cl_14_Waltz.wav": "a637052d9d1acc7b16b835656afd07463b8f4bcd095179776eca5e448f4edd45",
    "AuSep_3_vc_12_Spring.wav": "8d0af3c7b7f7978db2ee7a73e4a32a79ed9d01bb05df6f1fa78ee1613778a509",
    "Vid_12_Spring_vn_vn_vc.mp4": "1dcf171778ce373da131e1aaf60d2e7a94d627d8e8b4dd38245c9b07b9d68cfc",
    "Vid_14_Waltz_fl_fl_cl.mp4": "beb01360e8c6244ee4b4bd4d16e61bc51d64bb590ecce1679dd875391fea7f6d",
}


def verify(archive):
    # MD5 identifies the published Dryad archive; use SHA-256 for each selected file.
    if archive.stat().st_size != ARCHIVE["bytes"]:
        raise ValueError("Unexpected Dryad archive size")
    with archive.open("rb") as raw:
        if hashlib.file_digest(raw, lambda: hashlib.md5(usedforsecurity=False)).hexdigest() != ARCHIVE["md5"]:
            raise ValueError("Dryad archive checksum mismatch")
    found = set()
    with tarfile.open(archive, "r|gz") as package:
        for member in package:
            name = PurePosixPath(member.name).name
            if name not in EXPECTED_SHA256:
                continue
            if name in found or not member.isfile():
                raise ValueError("Duplicate or non-regular entry: " + name)
            with package.extractfile(member) as stream:
                digest = hashlib.sha256()
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != EXPECTED_SHA256[name]:
                raise ValueError("Source differs from registered mirror: " + name)
            found.add(name)
    if found != EXPECTED_SHA256.keys():
        raise ValueError("Missing: " + ", ".join(sorted(EXPECTED_SHA256.keys() - found)))
    print("Dryad archive and 10 selected SHA-256 hashes match.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    verify(parser.parse_args().archive)
