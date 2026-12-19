import sys, base64, zlib
s = open(sys.argv[1]).read().strip()
s += '=' * (-len(s) % 4)
xml = zlib.decompress(base64.urlsafe_b64decode(s)).decode()
open(sys.argv[2], 'w').write(xml)
print(len(xml))
