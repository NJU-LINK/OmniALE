import sys
from materials_tool import main
if __name__ == '__main__':
    sys.argv.insert(1, 'prepare')
    raise SystemExit(main())
