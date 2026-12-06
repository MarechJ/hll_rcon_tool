import subprocess
import sys
import textwrap


def test_offline_geometry_cannot_import_crcon_services_or_clients():
    script = textwrap.dedent("""
        import importlib.abc
        import sys

        class NoServices(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.split('.')[0] in {'rcon', 'rconweb', 'redis', 'sqlalchemy', 'hllrcon'}:
                    raise AssertionError('Unexpected service/client import: ' + fullname)

        sys.meta_path.insert(0, NoServices())
        from crcon_geofences import (
            Boundary, MapReference, Rectangle, Zone, evaluate_boundary, resolve_boundary,
        )
        definition = Boundary(
            id='stats', game='hll',
            zones=(Zone(id='area', rectangles=(Rectangle(
                x_min=-100, y_min=-100, x_max=100, y_max=100,
            ),)),),
        )
        reference = MapReference(game='hll', map_id='map', layer_id='layer', game_mode='warfare')
        boundary = resolve_boundary(definition, reference)
        assert evaluate_boundary(boundary, (0, 0, 0)).permitted is True
        assert evaluate_boundary(boundary, (200, 0, 0)).permitted is False
    """)
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
