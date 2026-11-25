"""Create synthetic Excel inputs without using customer or order data."""
import argparse
from pathlib import Path
from random import Random

from openpyxl import Workbook


def write(path, rows):
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    workbook.save(path)
    workbook.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    parser.add_argument('--stops', type=int, default=12)
    parser.add_argument('--drivers', type=int, default=3)
    args = parser.parse_args()
    if args.stops < 1 or args.drivers < 1:
        parser.error('Counts must be positive.')
    args.out.mkdir(parents=True, exist_ok=True)
    rng = Random(19)
    drivers = [['Driver Name', 'Start Address', 'Shift Start', 'Shift End', 'Capacity']]
    visits = [['Name', 'Address', 'lat', 'lng', 'Duration', 'Load', 'FromG', 'ToG']]
    for i in range(args.drivers):
        drivers.append([f'Demo Driver {i+1}', 'Demo depot', '08:00', '20:00', max(50, 3*args.stops//args.drivers)])
    for i in range(args.stops):
        visits.append([f'Demo Stop {i+1:03}', 'Demo stop', round(45.40+rng.random()*0.08, 6),
                       round(-73.56+rng.random()*0.10, 6), 3, 2, '08:00', '19:00'])
    for name, rows in [('drivers.xlsx', drivers), ('stops.xlsx', visits)]:
        path = args.out / name
        if path.exists():
            parser.error(f'Will not replace {path}')
        write(path, rows)


if __name__ == '__main__':
    main()
