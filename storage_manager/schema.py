"""
storage_manager/schema.py - Definición del esquema de directorios y rutas de almacenamiento.
Única fuente de verdad para la estructura de directorios del sistema persistente.

Reglas:
- STORAGE_ROOT apunta a D: con fallback automático a C: si D: no existe.
- Nunca falla por falta de unidad; degrada graciosamente registrando en el manifest.
- Todas las rutas son absolutas y normalizadas.
- resolve_root() es solo lectura: nunca crea directorios (la creación queda en ensure_structure()).
"""

from pathlib import Path
import logging
import os
from typing import Dict

logger = logging.getLogger(__name__)

# Raíz de almacenamiento: D: con fallback a C:\TRADING_AI si D: no existe
STORAGE_ROOT = "D:/TRADING_AI"

# Esquema de directorios relativo a STORAGE_ROOT
DIRECTORY_SCHEMA = {
    # Datos históricos de Binance
    "historical_data/binance": "Historical_Data/Binance",
    "historical_data/market": "Historical_Data/Market_Data",
    "historical_data/fundamentals": "Historical_Data/Fundamentals",
    # Memoria de agentes
    "memory/brain": "Agent_Memory/BRAIN",
    "memory/jev": "Agent_Memory/JEV",
    "memory/auditor": "Agent_Memory/Auditor",
    # Experimentos
    "experiments/kaggle": "Experiments/Kaggle_Results",
    "experiments/backtesting": "Experiments/Backtesting",
    "experiments/model_evals": "Experiments/Model_Evaluations",
    # Auditoría y versiones
    "audit_logs": "Audit_Logs",
    "model_versions": "Model_Versions",
    "backups": "Backups",
}


def resolve_root() -> Path:
    """
    Retorna la ruta absoluta del directorio raíz de almacenamiento.
    
    Si la unidad D: existe y es escribible, usa D:/TRADING_AI.
    Si no, usa C:/TRADING_AI y registra un warning.
    Nunca lanza excepción por falta de unidad (degradación documentada).
    
    IMPORTANTE: Esta función es SOLO LECTURA. No crea directorios.
    La creación de carpetas queda exclusivamente en ensure_structure().
    """
    d_path = Path("D:/TRADING_AI")
    c_path = Path("C:/TRADING_AI")
    
    # Verificar si D:/ existe (solo lectura, sin crear nada)
    d_root = Path("D:/")
    if d_root.exists() and os.access(str(d_root), os.W_OK):
        # D: existe y es escribible
        return d_path
    
    # D: no existe o no es escribible, usar C: como fallback
    logger.warning(
        "No se puede acceder a D:/TRADING_AI. Usando fallback C:/TRADING_AI"
    )
    return c_path


def get_dir(key: str) -> Path:
    """
    Retorna la ruta absoluta para una clave del DIRECTORY_SCHEMA.
    
    Args:
        key: Clave del DIRECTORY_SCHEMA (ej: "historical_data/binance")
        
    Returns:
        Ruta absoluta Path a ese directorio
        
    Raises:
        KeyError: Si la clave no existe en DIRECTORY_SCHEMA
    """
    if key not in DIRECTORY_SCHEMA:
        raise KeyError(f"Clave '{key}' no definida en DIRECTORY_SCHEMA. "
                       f"Claves disponibles: {list(DIRECTORY_SCHEMA.keys())}")
    
    relative_path = DIRECTORY_SCHEMA[key]
    return resolve_root() / relative_path


def ensure_structure() -> dict:
    """
    Crea todos los directorios definidos en DIRECTORY_SCHEMA.
    
    Es idempotente: puede llamarse múltiples veces sin efectos secundarios
    (exist_ok=True en todos los mkdir).
    
    Returns:
        Dict mapeando cada clave a la ruta Path creada.
    """
    root = resolve_root()
    root.mkdir(parents=True, exist_ok=True)
    
    created = {}
    for key, relative_path in DIRECTORY_SCHEMA.items():
        dir_path = root / relative_path
        dir_path.mkdir(parents=True, exist_ok=True)
        created[key] = dir_path
    
    return created


def list_all_dirs() -> dict:
    """
    Retorna todas las rutas de directorio del esquema como un diccionario.
    
    Returns:
        Dict mapeando cada clave a su Path absoluto.
    """
    root = resolve_root()
    return {key: root / relative_path for key, relative_path in DIRECTORY_SCHEMA.items()}