import os
import sys

SIZES = [16, 24, 32, 48, 64, 128, 256]


def find_source(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def main():
    try:
        from PIL import Image
    except ImportError:
        print("[ERROR] Pillow no está instalado. Instálalo con: pip install Pillow")
        sys.exit(1)

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assets_dir = os.path.join(base_dir, 'assets')
    os.makedirs(assets_dir, exist_ok=True)

    # Buscar posibles nombres de archivo de logo
    src = find_source([
        os.path.join(assets_dir, 'QuickTube.png'),
        os.path.join(assets_dir, 'QuickTube.png'),
        os.path.join(assets_dir, 'logo.png'),
        os.path.join(assets_dir, 'naira_studio_logo.png'),
    ])
    if not src:
        print('[ERROR] No se encontró una imagen fuente en assets/. Usa QuickTube.png o logo.png')
        sys.exit(2)

    dst = os.path.join(assets_dir, 'QuickTube.ico')

    img = Image.open(src).convert('RGBA')
    # Guardar ICO con múltiples tamaños
    img.save(dst, format='ICO', sizes=[(s, s) for s in SIZES])
    print(f'[OK] Icono generado: {dst}')


if __name__ == '__main__':
    main()
