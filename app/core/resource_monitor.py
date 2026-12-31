"""
Monitor de recursos real — processo SIGAA Sniper vs sistema (SIGAA Sniper 7.0.0).

Só reporta o que consegue medir com confiança via API nativa do Windows (`ctypes`
com `argtypes`/`restype` explícitos, sem dependências externas). Quando qualquer
medição não estiver disponível, devolve `None` — nunca inventa estimativas.

Diferencia explicitamente:
  - Processo SIGAA Sniper: RAM atual/média/pico/crescimento, CPU atual/média/pico,
    threads, uptime do processo, tamanho de bancos SQLite e logs.
  - Sistema operacional: RAM total/usada/percentual, CPU total do sistema, disco livre/total.
"""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple


def _suportado() -> bool:
    return sys.platform == "win32"


def medir_memoria_mb() -> Optional[float]:
    """Memória "working set" (RSS) do processo atual, em MB. None se não for possível medir."""
    if not _suportado():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)

        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetCurrentProcess.argtypes = []
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]

        handle = kernel32.GetCurrentProcess()
        contador = PROCESS_MEMORY_COUNTERS()
        contador.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(contador), contador.cb)
        if not ok:
            return None
        return contador.WorkingSetSize / (1024 * 1024)
    except Exception:
        return None


def medir_memoria_sistema() -> Optional[Dict[str, float]]:
    """Memória RAM total e usada do computador (Windows GlobalMemoryStatusEx)."""
    if not _suportado():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", wintypes.DWORD),
                ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
        kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return None
        total_mb = st.ullTotalPhys / (1024 * 1024)
        disp_mb = st.ullAvailPhys / (1024 * 1024)
        usada_mb = max(0.0, total_mb - disp_mb)
        return {
            "total_mb": round(total_mb, 1),
            "usada_mb": round(usada_mb, 1),
            "disponivel_mb": round(disp_mb, 1),
            "percentual": float(st.dwMemoryLoad),
        }
    except Exception:
        return None


def _tempo_cpu_processo_seg() -> Optional[float]:
    """Soma do tempo de CPU (kernel+usuário) consumido pelo processo até agora, em segundos."""
    if not _suportado():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
            ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
        ]

        handle = kernel32.GetCurrentProcess()
        criacao, saida, kernel, usuario = FILETIME(), FILETIME(), FILETIME(), FILETIME()
        ok = kernel32.GetProcessTimes(handle, ctypes.byref(criacao), ctypes.byref(saida), ctypes.byref(kernel), ctypes.byref(usuario))
        if not ok:
            return None

        def para_100ns(ft):
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        total_100ns = para_100ns(kernel) + para_100ns(usuario)
        return total_100ns / 10_000_000  # 100ns -> segundos
    except Exception:
        return None


def _tempos_cpu_sistema() -> Optional[Tuple[int, int, int]]:
    """Retorna `(idle, kernel, user)` em ticks de 100ns via GetSystemTimes."""
    if not _suportado():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetSystemTimes.argtypes = [
            ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
        ]
        kernel32.GetSystemTimes.restype = wintypes.BOOL
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        if not kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None

        def v(ft):
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        return v(idle), v(kernel), v(user)
    except Exception:
        return None


def medir_cpu_percentual(intervalo_seg: float = 0.5) -> Optional[float]:
    """Mede o % de CPU usado pelo processo NO INTERVALO dado (bloqueia por `intervalo_seg`)."""
    t0_wall = time.perf_counter()
    t0_cpu = _tempo_cpu_processo_seg()
    if t0_cpu is None:
        return None
    time.sleep(intervalo_seg)
    t1_wall = time.perf_counter()
    t1_cpu = _tempo_cpu_processo_seg()
    if t1_cpu is None:
        return None

    decorrido_wall = t1_wall - t0_wall
    decorrido_cpu = t1_cpu - t0_cpu
    if decorrido_wall <= 0:
        return None

    num_cpus = os.cpu_count() or 1
    return (decorrido_cpu / decorrido_wall / num_cpus) * 100


def _tamanho_caminho_bytes(caminho: str) -> int:
    if not os.path.exists(caminho):
        return 0
    if os.path.isfile(caminho):
        try:
            return os.path.getsize(caminho)
        except OSError:
            return 0
    total = 0
    for raiz, _dirs, arquivos in os.walk(caminho):
        for arq in arquivos:
            try:
                total += os.path.getsize(os.path.join(raiz, arq))
            except OSError:
                continue
    return total


def resumo_armazenamento() -> Dict[str, Any]:
    """Tamanhos reais em disco: histórico SQLite, catálogo, benchmarks, logs e disco livre."""
    from app.utils.paths import pasta_data, pasta_logs, raiz_projeto

    p_data = pasta_data()
    p_logs = pasta_logs()
    p_raiz = raiz_projeto()

    disco = None
    try:
        uso = shutil.disk_usage(p_raiz)
        disco = {
            "total_gb": round(uso.total / (1024 ** 3), 2),
            "usado_gb": round(uso.used / (1024 ** 3), 2),
            "livre_gb": round(uso.free / (1024 ** 3), 2),
            "percentual": round((uso.used / uso.total) * 100, 1) if uso.total else None,
        }
    except OSError:
        pass

    hist_b = sum(_tamanho_caminho_bytes(os.path.join(p_data, n)) for n in ("historico.db", "historico.db-wal", "historico.db-shm"))
    cat_b = sum(_tamanho_caminho_bytes(os.path.join(p_data, n)) for n in ("catalogo.db", "catalogo.db-wal", "catalogo.db-shm"))
    bench_b = sum(_tamanho_caminho_bytes(os.path.join(p_data, n)) for n in ("benchmarks.db", "benchmarks.db-wal", "benchmarks.db-shm"))
    logs_b = _tamanho_caminho_bytes(p_logs) + _tamanho_caminho_bytes(os.path.join(p_data, "sigaa_sniper_audit.json"))

    return {
        "disco": disco,
        "historico_mb": round(hist_b / (1024 * 1024), 3),
        "catalogo_mb": round(cat_b / (1024 * 1024), 3),
        "benchmarks_mb": round(bench_b / (1024 * 1024), 3),
        "logs_mb": round(logs_b / (1024 * 1024), 3),
    }


def resumo_recursos(medir_cpu: bool = False) -> dict:
    """Usado pelo diagnóstico/dashboard. `medir_cpu=True` bloqueia ~0.5s — só
    ative quando o usuário pedir explicitamente (botão), nunca automaticamente."""
    resultado = {
        "memoria_mb": medir_memoria_mb(),
        "cpu_percentual": None,
        "num_cpus_logicos": os.cpu_count(),
        "pid": os.getpid(),
    }
    if medir_cpu:
        resultado["cpu_percentual"] = medir_cpu_percentual()
    return resultado


class MonitorRecursos:
    """Coletor leve e sob demanda (sem threads de fundo extras) que mede CPU/RAM
    reais entre chamadas consecutivas, guardando histórico circular para gráficos."""

    def __init__(self, max_amostras: int = 180):
        self._lock = threading.Lock()
        self._inicio_app = time.time()
        self._ult_wall: Optional[float] = None
        self._ult_cpu_proc: Optional[float] = None
        self._ult_cpu_sys: Optional[Tuple[int, int, int]] = None
        self._ram_inicial_mb: Optional[float] = medir_memoria_mb()
        self._amostras: Deque[Dict[str, Any]] = deque(maxlen=max_amostras)

    def amostrar_pronto(self, *args, **kwargs) -> Dict[str, Any]:
        """Para quem mostra uma leitura só: o uso de CPU é a diferença entre duas amostras, então a primeira nunca o tem."""
        leitura = self.amostrar(*args, **kwargs)
        if leitura["app"]["cpu_atual_pct"] is None:
            time.sleep(0.2)
            leitura = self.amostrar(*args, **kwargs)
        return leitura

    def amostrar(self, motor_snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Coleta uma medição real não bloqueante (calcula CPU pelo delta desde a
        amostra anterior, nunca dorme nem trava a interface)."""
        agora_wall = time.perf_counter()
        agora_ts = time.time()
        ram_app = medir_memoria_mb()
        ram_sys = medir_memoria_sistema()
        cpu_proc_abs = _tempo_cpu_processo_seg()
        cpu_sys_abs = _tempos_cpu_sistema()
        num_cpus = os.cpu_count() or 1

        cpu_app_pct: Optional[float] = None
        cpu_sys_pct: Optional[float] = None

        with self._lock:
            if self._ram_inicial_mb is None and ram_app is not None:
                self._ram_inicial_mb = ram_app
            if self._ult_wall is not None and (agora_wall - self._ult_wall) >= 0.05:
                dt_wall = agora_wall - self._ult_wall
                if cpu_proc_abs is not None and self._ult_cpu_proc is not None:
                    d_cpu = max(0.0, cpu_proc_abs - self._ult_cpu_proc)
                    cpu_app_pct = round(min(100.0, (d_cpu / dt_wall / num_cpus) * 100.0), 2)
                if cpu_sys_abs is not None and self._ult_cpu_sys is not None:
                    d_idle = cpu_sys_abs[0] - self._ult_cpu_sys[0]
                    d_kernel = cpu_sys_abs[1] - self._ult_cpu_sys[1]
                    d_user = cpu_sys_abs[2] - self._ult_cpu_sys[2]
                    d_total = d_kernel + d_user
                    if d_total > 0:
                        cpu_sys_pct = round(max(0.0, min(100.0, ((d_total - d_idle) / d_total) * 100.0)), 2)

            self._ult_wall = agora_wall
            self._ult_cpu_proc = cpu_proc_abs
            self._ult_cpu_sys = cpu_sys_abs

            ponto = {
                "t": round(agora_ts, 2),
                "ram_app_mb": round(ram_app, 2) if ram_app is not None else None,
                "cpu_app_pct": cpu_app_pct,
                "ram_sys_pct": ram_sys["percentual"] if ram_sys else None,
                "cpu_sys_pct": cpu_sys_pct,
                "threads": threading.active_count(),
            }
            self._amostras.append(ponto)
            serie = list(self._amostras)

        rams = [p["ram_app_mb"] for p in serie if p["ram_app_mb"] is not None]
        cpus = [p["cpu_app_pct"] for p in serie if p["cpu_app_pct"] is not None]
        crescimento_mb = (
            round(ram_app - self._ram_inicial_mb, 2)
            if (ram_app is not None and self._ram_inicial_mb is not None)
            else None
        )

        # Métricas do motor (somente quando existe execução; 0/parado quando ocioso)
        ms = motor_snapshot or {}
        workers_lista = ms.get("workers") or []
        alvos_lista = ms.get("alvos") or []
        cont = ms.get("contadores") or {}
        tel = ms.get("telemetria") or {}
        lat = tel.get("latencia") or {}
        disj = ms.get("disjuntor") or {}
        em_execucao = bool(ms and ms.get("fase") not in (None, "encerrado"))

        return {
            "medido_em": agora_ts,
            "pid": os.getpid(),
            "num_cpus_logicos": num_cpus,
            "uptime_app_seg": round(agora_ts - self._inicio_app, 1),
            "app": {
                "cpu_atual_pct": cpu_app_pct,
                "cpu_media_pct": round(sum(cpus) / len(cpus), 2) if cpus else None,
                "cpu_pico_pct": round(max(cpus), 2) if cpus else None,
                "ram_atual_mb": round(ram_app, 2) if ram_app is not None else None,
                "ram_media_mb": round(sum(rams) / len(rams), 2) if rams else None,
                "ram_pico_mb": round(max(rams), 2) if rams else None,
                "ram_inicial_mb": round(self._ram_inicial_mb, 2) if self._ram_inicial_mb is not None else None,
                "crescimento_memoria_mb": crescimento_mb,
                "threads": threading.active_count(),
            },
            "sistema": {
                "cpu_total_pct": cpu_sys_pct,
                "ram": ram_sys,
            },
            "motor": {
                "em_execucao": em_execucao,
                "fase": ms.get("fase") or "parado",
                "workers_total": len(workers_lista) if em_execucao else 0,
                "workers_ativos": sum(1 for w in workers_lista if w.get("estado") != "encerrado") if em_execucao else 0,
                "tarefas_ativas": sum(1 for a in alvos_lista if a.get("ativo")) if em_execucao else 0,
                "tarefas_pendentes": sum(1 for a in alvos_lista if a.get("estado") in ("aguardando", "buscando", "sem_vagas", "vaga")) if em_execucao else 0,
                "conexoes_estimadas_pool": len(workers_lista) if em_execucao else 0,
                "tempo_execucao_seg": round(agora_ts - ms["inicio"], 1) if (em_execucao and ms.get("inicio")) else 0.0,
                "latencia_recente_ms": round(lat["recente"], 1) if lat.get("recente") is not None else None,
                "latencia_media_ms": round(lat["media"], 1) if lat.get("media") is not None else None,
                "erros_total": sum(v.get("total", 0) for v in (tel.get("erros") or {}).values()),
                "reconexoes": int(cont.get("relogins", 0)) + int(cont.get("reconexoes_suaves", 0)),
                "disjuntor_estado": disj.get("estado") or "fechado",
                "disjuntor_aberturas": int(disj.get("aberturas") or 0),
                "limite_req_por_seg": ms.get("limite_req_por_seg"),
            },
            "armazenamento": resumo_armazenamento(),
            "historico": serie[-90:],
        }


_monitor_padrao: Optional[MonitorRecursos] = None


def obter_monitor_recursos() -> MonitorRecursos:
    global _monitor_padrao
    if _monitor_padrao is None:
        _monitor_padrao = MonitorRecursos()
    return _monitor_padrao
