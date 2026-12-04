"""
storage_manager/disk_check.py - Verificación de disco y benchmark de lectura/escritura.

Script ejecutable que reporta el estado de las unidades C: y D: sin modificar nada.
Sale siempre con código 0 (es solo informativo).

Uso:
    python -m storage_manager.disk_check
"""

import shutil
import os
import sys
import time
from pathlib import Path


def get_drive_info(drive_letter: str) -> dict:
    """
    Obtiene información de una unidad de disco.
    
    Args:
        drive_letter: Letra de unidad (ej: "C:", "D:")
        
    Returns:
        Dict con exists, free_bytes, total_bytes, used_bytes, free_gb, total_gb, used_gb
        O None si la unidad no existe.
    """
    path = Path(f"{drive_letter}/")
    if not path.exists():
        return {"letter": drive_letter, "exists": False}
    
    try:
        usage = shutil.disk_usage(str(path))
    except (OSError, PermissionError) as e:
        return {
            "letter": drive_letter,
            "exists": True,
            "error": f"No se pudo obtener información de uso: {e}",
        }
    
    return {
        "letter": drive_letter,
        "exists": True,
        "free_bytes": usage.free,
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_gb": usage.free / (1024 ** 3),
        "total_gb": usage.total / (1024 ** 3),
        "used_gb": usage.used / (1024 ** 3),
    }


def benchmark_drive(drive_letter: str, size_mb: int = 10) -> dict:
    """
    Realiza un benchmark de escritura/lectura secuencial en una unidad.
    
    Args:
        drive_letter: Letra de unidad (ej: "C:", "D:")
        size_mb: Tamaño del archivo de prueba en MB (default: 10)
        
    Returns:
        Dict con write_mbps y read_mbps, o None si no se pudo ejecutar.
    """
    path = Path(f"{drive_letter}/")
    if not path.exists():
        return {"letter": drive_letter, "exists": False}
    
    # Crear directorio temporal en la unidad
    test_dir = path / "disk_check_tmp"
    try:
        test_dir.mkdir(parents=True, exist_ok=True)
    except (OSError, PermissionError):
        return {
            "letter": drive_letter,
            "exists": True,
            "error": "No se pudo crear directorio temporal (sin permisos de escritura)",
        }
    
    test_file = test_dir / "disk_check_test.bin"
    test_data = os.urandom(1024 * 1024)  # 1 MB chunks
    total_bytes = size_mb * 1024 * 1024
    
    write_result = None
    read_result = None
    
    try:
        # Benchmark de escritura
        start = time.perf_counter()
        bytes_written = 0
        with open(test_file, "wb") as f:
            while bytes_written < total_bytes:
                f.write(test_data)
                bytes_written += len(test_data)
                f.flush()
                os.fsync(f.fileno())
        write_elapsed = time.perf_counter() - start
        write_mbps = total_bytes / write_elapsed / (1024 * 1024)
        
        # Benchmark de lectura
        start = time.perf_counter()
        bytes_read = 0
        with open(test_file, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                bytes_read += len(chunk)
        read_elapsed = time.perf_counter() - start
        read_mbps = total_bytes / read_elapsed / (1024 * 1024)
        
        return {
            "letter": drive_letter,
            "exists": True,
            "write_mbps": round(write_mbps, 2),
            "read_mbps": round(read_mbps, 2),
        }
    except Exception as e:
        return {
            "letter": drive_letter,
            "exists": True,
            "error": f"Error en benchmark: {e}",
        }
    finally:
        # Limpiar archivo temporal
        try:
            if test_file.exists():
                test_file.unlink()
        except OSError:
            pass
        try:
            test_dir.rmdir()
        except OSError:
            pass


def main():
    """Punto de entrada principal del script."""
    print("=" * 70)
    print("DISK CHECK - Verificación de unidades y benchmark de rendimiento")
    print("=" * 70)
    
    drives = ["C:", "D:"]
    results = []
    
    for letter in drives:
        print(f"\n{'=' * 70}")
        print(f"Unidad {letter}")
        print(f"{'=' * 70}")
        
        info = get_drive_info(letter)
        
        if not info.get("exists", False):
            print(f"  Estado: NO DISPONIBLE (la unidad no existe)")
            results.append(info)
            continue
        
        if "error" in info:
            print(f"  Estado: ERROR - {info['error']}")
            results.append(info)
            continue
        
        print(f"  Estado: DISPONIBLE")
        print(f"  Espacio total:  {info['total_gb']:>10.2f} GB")
        print(f"  Espacio libre:  {info['free_gb']:>10.2f} GB")
        print(f"  Espacio usado:  {info['used_gb']:>10.2f} GB")
        print(f"  Uso:            {info['used_gb'] / info['total_gb'] * 100:.1f}%")
        
        # Benchmark
        print(f"\n  Benchmark de escritura/lectura (10 MB)...")
        bench = benchmark_drive(letter)
        
        if "error" in bench:
            print(f"  Error: {bench['error']}")
        else:
            print(f"  Escritura: {bench['write_mbps']:>8.2f} MB/s")
            print(f"  Lectura:   {bench['read_mbps']:>8.2f} MB/s")
        
        results.append({**info, **bench})
    
    # Resumen tabulado
    print("\n" + "=" * 70)
    print("RESUMEN")
    print("=" * 70)
    print(f"{'Unidad':<10} {'Estado':<15} {'Libre (GB)':<15} {'Total (GB)':<15} {'Escritura (MB/s)':<20} {'Lectura (MB/s)':<20}")
    print("-" * 70)
    
    for info in results:
        letter = info["letter"]
        if not info.get("exists", False):
            status = "NO DISPONIBLE"
            free_gb = "-"
            total_gb = "-"
            write_mbps = "-"
            read_mbps = "-"
        elif "error" in info:
            status = "ERROR"
            free_gb = "-"
            total_gb = "-"
            write_mbps = "-"
            read_mbps = "-"
        else:
            status = "DISPONIBLE"
            free_gb = f"{info['free_gb']:.2f}"
            total_gb = f"{info['total_gb']:.2f}"
            write_mbps = f"{info.get('write_mbps', 'N/A')}"
            read_mbps = f"{info.get('read_mbps', 'N/A')}"
        
        print(f"{letter:<10} {status:<15} {free_gb:<15} {total_gb:<15} {write_mbps:<20} {read_mbps:<20}")
    
    print("=" * 70)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())