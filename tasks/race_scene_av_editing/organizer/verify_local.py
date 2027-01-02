import hashlib,sys
with open(sys.argv[1],"rb") as f: ok=hashlib.file_digest(f,"sha256").hexdigest()=="fd4d80ab4fb57643992e036a541d03d3857298602b15d2d9ca54345bc69c59df"
print("MATCH" if ok else "MISMATCH")
sys.exit(0 if ok else 1)
