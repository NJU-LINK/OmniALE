"""Verify URMP Piece 44 files inside the official Dryad Dataset.tar.gz archive."""
import hashlib
import sys
import tarfile
from pathlib import Path

ARCHIVE_SIZE = 12097672571
ARCHIVE_MD5 = "8452b1a734fad6f3c10bd19940bc09b4"
EXPECTED_SHA256 = {
    "AuMix_44_K515_vn_vn_va_va_vc.wav": "f34884aaf903e63b173bec47760c69aa1aca88716f511e2afb3c0ee1ad5f9130",
    "AuSep_1_vn_44_K515.wav": "f318878bb1cab8cf12800c5a7363ee6feecbea21eae73799d16e5f9bcda00898",
    "AuSep_2_vn_44_K515.wav": "06daa5fde094e1bd105e353bb906dc66dbbe18f1cba6f76f643d2dad1878f918",
    "AuSep_3_va_44_K515.wav": "4d66b848a79f1760a116e439f46c2facb17fc0caecdcf8fb61b757cf0b1a5af0",
    "AuSep_4_va_44_K515.wav": "1d4fe778f36a5433cfff906ae1a955e4e63a6d1997844ed1bcb6fbaad16b7f3c",
    "AuSep_5_vc_44_K515.wav": "5a5802ea2187078ae3744942640de1ddaec4c9cbd728755377f42296b47845ed",
    "F0s_1_vn_44_K515.txt": "a62484ec548b08d7ddbd64837723ca84760210fe73b648d38ca87936d8b7e55b",
    "F0s_2_vn_44_K515.txt": "b9f33c84d642bcd8ddf96ef90c8cead95da6006d79b64c1f74ea96ae41f9db81",
    "F0s_3_va_44_K515.txt": "79bef9641b048ba580178de23c7e8754bc64878c0a40c3b27862a43290dfd03c",
    "F0s_4_va_44_K515.txt": "a70e3ec61c6fb77fde350cb57e487f2b91586321da7b192ad03d099db3bdead2",
    "F0s_5_vc_44_K515.txt": "59805050c95efdefc8f00f7b85b37bb18913c35ec70f893e72149de8a2bd1e61",
    "Notes_1_vn_44_K515.txt": "766ff2d4b2d43c44c4104469bce42967b847021939b04a0142adb0ae07f83ca6",
    "Notes_2_vn_44_K515.txt": "5728efd7cfdc1f16bde14e63a451a5fbeb008a91d1ac542389042e528a93234e",
    "Notes_3_va_44_K515.txt": "c19688c94b1cd1e6a046c28e062bf7bedd94a5311b01687430551f8fa762c041",
    "Notes_4_va_44_K515.txt": "07ecaf3a9363f2c26121a0917664af9577508d060d19c04caefc0f05d035b0dd",
    "Notes_5_vc_44_K515.txt": "7b527baacefbb867790b372e350a40a96e67dae5666223a75fb002b5b407aadc",
    "Sco_44_K515_vn_vn_va_va_vc.mid": "f2a2ad4194a572ff00ac3248f178a12d832b24f31b153aaa7743cc0cb5fc3084",
    "Sco_44_K515_vn_vn_va_va_vc.pdf": "b36b9df1325503b83abf308f4601f89e34412583dbc5b2e47715adec4f06caf1",
    "Vid_44_K515_vn_vn_va_va_vc.mp4": "0a3ef819904bf94a0cab65324934d145824fe22eca153069e3ce168ab7cefee6",
}

f = Path(sys.argv[1])
assert f.stat().st_size == ARCHIVE_SIZE
with f.open("rb") as fp:
    assert hashlib.file_digest(fp, "md5").hexdigest() == ARCHIVE_MD5
reg = dict(EXPECTED_SHA256)
with tarfile.open(f, mode="r|gz", bufsize=2**20) as archive:
    for x in archive:
        name = Path(x.name).name
        if name in reg and x.isfile():
            assert hashlib.file_digest(archive.extractfile(x), "sha256").hexdigest() == reg.pop(name), name
assert not reg, reg
print("19/19 archive matches")
