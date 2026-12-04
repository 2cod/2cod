import os, time, psutil, json, gc, random, sys
from datetime import datetime

def get_ram_usage():
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)

def get_object_size(obj):
    """Tamaño real del objeto en memoria (bytes)"""
    return sys.getsizeof(obj)

def generate_realistic_context(token_target: int) -> dict:
    char_target = token_target * 4
    num_messages = max(1, token_target // 200)
    messages = []
    for i in range(num_messages):
        messages.append({
            "role": "user" if i % 2 == 0 else "assistant",
            "content": f"Análisis BTCUSDT: RSI={random.uniform(30,70):.1f}, EMA50={random.uniform(20000,30000):.1f}, EMA200={random.uniform(18000,28000):.1f}, Precio={random.uniform(20000,35000):.1f}. " * 3,
            "timestamp": datetime.now().isoformat(),
            "agent": ["BRAIN", "JEV", "AUDITOR"][i % 3],
            "confidence": random.uniform(0.5, 0.95),
            "metadata": {
                "symbol": "BTCUSDT", "timeframe": "1h",
                "indicators": {"rsi": random.uniform(30,70), "ema_50": random.uniform(20000,30000), "ema_200": random.uniform(18000,28000), "adx": random.uniform(15,40), "atr": random.uniform(200,800)},
                "risk_params": {"stop_loss_pct": 0.02, "take_profit_pct": 0.04, "max_position_pct": 0.1}
            }
        })
    num_klines = max(10, token_target // 50)
    market_data = [{"timestamp": int((datetime.now().timestamp() - i * 3600) * 1000), "open": random.uniform(20000,35000), "high": random.uniform(21000,36000), "low": random.uniform(19000,34000), "close": random.uniform(20000,35000), "volume": random.uniform(100,5000)} for i in range(num_klines)]
    return {"conversation_history": messages, "market_data": market_data, "current_analysis": {"symbol": "BTCUSDT", "signals": ["BUY" if random.random() > 0.5 else "SELL" for _ in range(5)], "reasoning": "Análisis de convergencia RSI/EMA con filtro ADX. " * 10, "risk_assessment": {"daily_loss_pct": random.uniform(0,3), "open_positions": random.randint(0,3), "exposure_usd": random.uniform(0,5000)}}, "agent_states": {"BRAIN": {"last_action": "research", "confidence": 0.8}, "JEV": {"last_action": "evaluate", "confidence": 0.7}, "AUDITOR": {"last_action": "audit", "confidence": 0.6}}}

def get_ram_usage():
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)

def get_total_size(obj, seen=None):
    """Calcula tamaño real recursivo de un objeto (incluye referencias)"""
    if seen is None:
        seen = set()
    obj_id = id(obj)
    if obj_id in seen:
        return 0
    seen.add(obj_id)
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        size += sum([get_total_size(k, seen) + get_total_size(v, seen) for k, v in obj.items()])
    elif isinstance(obj, (list, tuple, set)):
        size += sum([get_total_size(i, seen) for i in obj])
    return size

def generate_realistic_context(token_target: int) -> dict:
    char_target = token_target * 4
    num_messages = max(1, token_target // 200)
    messages = []
    for i in range(num_messages):
        messages.append({
            "role": "user" if i % 2 == 0 else "assistant",
            "content": f"Análisis BTCUSDT: RSI={random.uniform(30,70):.1f}, EMA50={random.uniform(20000,30000):.1f}, EMA200={random.uniform(18000,28000):.1f}, Precio={random.uniform(20000,35000):.1f}. " * 3,
            "timestamp": datetime.now().isoformat(),
            "agent": ["BRAIN", "JEV", "AUDITOR"][i % 3],
            "confidence": random.uniform(0.5, 0.95),
            "metadata": {
                "symbol": "BTCUSDT", "timeframe": "1h",
                "indicators": {"rsi": random.uniform(30,70), "ema_50": random.uniform(20000,30000), "ema_200": random.uniform(18000,28000), "adx": random.uniform(15,40), "atr": random.uniform(200,800)},
                "risk_params": {"stop_loss_pct": 0.02, "take_profit_pct": 0.04, "max_position_pct": 0.1}
            }
        })
    num_klines = max(10, token_target // 50)
    market_data = [{"timestamp": int((datetime.now().timestamp() - i * 3600) * 1000), "open": random.uniform(20000,35000), "high": random.uniform(21000,36000), "low": random.uniform(19000,34000), "close": random.uniform(20000,35000), "volume": random.uniform(100,5000)} for i in range(num_klines)]
    return {"conversation_history": messages, "market_data": market_data, "current_analysis": {"symbol": "BTCUSDT", "signals": ["BUY" if random.random() > 0.5 else "SELL" for _ in range(5)], "reasoning": "Análisis de convergencia RSI/EMA con filtro ADX. " * 10, "risk_assessment": {"daily_loss_pct": random.uniform(0,3), "open_positions": random.randint(0,3), "exposure_usd": random.uniform(0,5000)}}, "agent_states": {"BRAIN": {"last_action": "research", "confidence": 0.8}, "JEV": {"last_action": "evaluate", "confidence": 0.7}, "AUDITOR": {"last_action": "audit", "confidence": 0.6}}}

def get_ram_usage():
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)

def test_context_size():
    """Test tamaño real en memoria de contextos de diferentes tamaños"""
    gc.collect(); time.sleep(0.2)
    base = get_ram_usage()
    results = {}
    
    for tokens in [1000, 2000, 5000, 10000, 20000, 50000]:
        gc.collect(); time.sleep(0.1)
        before = get_ram_usage()
        ctx = generate_realistic_context(tokens)
        serialized = json.dumps(ctx, default=str)
        actual_size = get_total_size(ctx) / (1024 * 1024)  # MB reales
        after = get_ram_usage()
        
        results[tokens] = {
            "target_tokens": tokens,
            "actual_tokens": len(serialized) // 4,
            "json_size_kb": round(len(json.dumps(ctx, default=str)) / 1024, 2),
            "ram_before_mb": round(get_ram_usage(), 2),
            "ram_after_mb": round(after, 2),
            "ram_delta_mb": round(after - before, 2),
            "object_size_mb": round(actual_size, 3)
        }
        del ctx, serialized
    
    return results

def test_multi_agent():
    """Test multi-agente con medición por sys.getsizeof (tamaño real objetos)"""
    gc.collect(); time.sleep(0.2)
    base_rss = get_ram_usage()
    
    agents = []
    sizes = []
    rss_readings = [get_ram_usage()]
    
    for name in ["BRAIN", "JEV", "AUDITOR"]:
        gc.collect(); time.sleep(0.1)
        agent = generate_realistic_context(5000)
        agents.append(agent)
        size_mb = get_total_size(agent) / (1024 * 1024)
        sizes.append(size_mb)
        rss_readings.append(get_ram_usage())
    
    # Cálculo incremental
    increments = [rss_readings[i+1] - rss_readings[i] for i in range(len(rss_readings)-1)]
    
    return {
        "base_rss_mb": round(rss_readings[0], 2),
        "rss_after_1": round(rss_readings[1], 2),
        "rss_after_2": round(rss_readings[2], 2),
        "rss_after_3": round(rss_readings[3], 2),
        "rss_increment_1": round(increments[0], 2),
        "rss_increment_2": round(increments[1], 2),
        "rss_increment_3": round(increments[2], 2),
        "total_rss_added": round(rss_readings[3] - rss_readings[0], 2),
        "per_agent_rss_mb": round(sum(increments) / 3, 2) if increments else 0.0,
        "per_agent_object_mb": round(sum(sizes) / 3, 3)
    }

def estimate_max_agents(available_ram_gb: float, per_agent_mb: float, safety_margin_gb: float = 1.0) -> int:
    if per_agent_mb <= 0:
        return 0
    available_for_agents = max(0, available_ram_gb - 1.0) * 1024
    return int(available_for_agents / per_agent_mb)

if __name__ == "__main__":
    print("=" * 60)
    print("BENCHMARK HARDWARE - CAPACIDAD MULTIAGENTE")
    print("=" * 60)
    
    vm = psutil.virtual_memory()
    system_ram_gb = vm.total / (1024**3)
    available_ram_gb = vm.available / (1024**3)
    
    print(f"\n1. SISTEMA:")
    print(f"   RAM Total: {system_ram_gb:.2f} GB")
    print(f"   RAM Disponible: {available_ram_gb:.2f} GB")
    print(f"   RAM Usada: {system_ram_gb - available_ram_gb:.2f} GB")
    
    print(f"\n2. ESCALABILIDAD CONTEXTO INDIVIDUAL:")
    context_scaling = test_context_size()
    for tokens, data in context_scaling.items():
        print(f"   {tokens:>6} tokens -> {data['actual_tokens']:>6} reales | RSS: {data['ram_after_mb']:>6.1f} MB (+{data['ram_delta_mb']:.2f} MB) | Obj: {data['object_size_mb']:.3f} MB | JSON: {data['json_size_kb']:>6.2f} KB")
    
    print(f"\n3. TEST MULTI-AGENTE (3 agentes x 5000 tokens):")
    multi = test_multi_agent()
    print(f"   RSS Base: {multi['base_rss_mb']:.2f} MB")
    print(f"   Tras Agente 1: {multi['rss_after_1']:.2f} MB (+{multi['rss_increment_1']:.2f} MB) | Obj: {multi['per_agent_object_mb']:.3f} MB")
    print(f"   Tras Agente 2: {multi['rss_after_2']:.2f} MB (+{multi['rss_increment_2']:.2f} MB)")
    print(f"   Tras Agente 3: {multi['rss_after_3']:.2f} MB (+{multi['rss_increment_3']:.2f} MB)")
    print(f"   Total RSS añadido: {multi['total_rss_added']:.2f} MB")
    print(f"   Por agente (RSS): {multi['per_agent_rss_mb']:.2f} MB")
    print(f"   Por agente (obj real): {multi['per_agent_object_mb']:.3f} MB")
    
    # Estimación usando tamaño real de objetos (más conservador)
    per_agent_mb = max(multi['per_agent_object_mb'], 0.5)  # Mínimo 0.5 MB conservador
    safety_margin_gb = 1.0
    max_agents = estimate_max_agents(available_ram_gb, per_agent_mb)
    
    # También estimación conservadora: 2-4 MB por agente (buffer para pandas, numpy, etc.)
    conservative_per_agent = 4.0  # MB
    conservative_max = estimate_max_agents(available_ram_gb, conservative_per_agent)
    
    print(f"\n4. ESTIMACIÓN CAPACIDAD MÁXIMA:")
    print(f"   RAM por agente (obj real): {multi['per_agent_object_mb']:.3f} MB")
    print(f"   RAM por agente (RSS): {multi['per_agent_rss_mb']:.2f} MB")
    print(f"   Estimación conservadora (4 MB/agente): {conservative_max} agentes")
    print(f"   Estimación realista ({per_agent_mb:.1f} MB/agente): {max_agents} agentes")
    print(f"   RAM disponible para agentes (menos 1GB margin): {max(0, available_ram_gb - 1.0) * 1024:.0f} MB")
    
    rec = "turn_based" if max_agents <= 1 else "limited_concurrent" if max_agents <= 3 else "full_concurrent"
    print(f"   Recomendación: {rec.upper()}")
    
    # Guardar resultados
    output = {
        "timestamp": datetime.now().isoformat(),
        "system": {
            "total_ram_gb": round(system_ram_gb, 2),
            "available_ram_gb": round(available_ram_gb, 2),
            "used_ram_gb": round(system_ram_gb - available_ram_gb, 2)
        },
        "context_scaling": context_scaling,
        "multi_agent_test": multi,
        "capacity_estimate": {
            "per_agent_rss_mb": round(multi['per_agent_rss_mb'], 2),
            "per_agent_object_mb": round(multi['per_agent_object_mb'], 3),
            "conservative_per_agent_mb": 4.0,
            "safety_margin_gb": 1.0,
            "available_for_agents_mb": round(max(0, available_ram_gb - 1.0) * 1024, 0),
            "recommended_max_agents": max_agents,
            "conservative_max_agents": conservative_max,
            "architecture_recommendation": "turn_based" if max_agents <= 1 else "limited_concurrent" if max_agents <= 3 else "full_concurrent"
        }
    }
    
    with open("benchmark_results.json", "w") as f:
        json.dump(output, f, indent=2)
    
    print(f"\n✅ Resultados guardados en benchmark_results.json")
    print(f"🏁 MÁXIMO AGENTES (conservador 4MB): {conservative_max} | Recomendación: {rec.upper()}")

if __name__ == "__main__":
    import time, psutil, json, gc, random, sys
    from datetime import datetime
    
    # Re-definir funciones aquí para que el script sea autocontenido
    # ... (código duplicado intencionalmente para script standalone)
    pass