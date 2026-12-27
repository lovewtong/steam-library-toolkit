"""Fixed, read-only suggestions shared by the picker and history diagnostics."""
from steam_library_toolkit.sources.client_diagnostics import PICS_ERRORS, PLAYTIME_ERRORS


def recovery_hint(report: dict) -> str:
    """Never interpolate diagnostic fields, local paths or free-form source errors."""
    code = report.get('error_code')
    stage = report.get('stage')
    if report.get('evidence') == 'invalid':
        return '请保留现有文件，核对系统时间和原始诊断记录。'
    clock = report.get('required_playtime_error')
    detail = (PLAYTIME_ERRORS[clock] + '。' if code == 'STRICT_SOURCE_FAILED'
              and isinstance(clock, str) and clock in PLAYTIME_ERRORS else '')
    pics = report.get('required_pics_error')
    if isinstance(pics, str) and pics in PICS_ERRORS:
        return f'{detail}{PICS_ERRORS[pics]}。请保持原采集范围和许可要求，稍后重试。如设置了较短的 --pics-timeout，可移除该参数。'
    if code == 'SUSPICIOUS_REMOVAL':
        return '清单缩减超过保护阈值。请核对账号、家庭共享和采集范围，保留原库并在独立目录复采比对。'
    if code in ('ACCOUNT_MISMATCH', 'MEMBERSHIP_SCOPE_CHANGED', 'CANDIDATE_TARGET_CONFLICT'):
        return '请核对目标库的账号和采集范围。不同账号、范围或候选库请使用独立输出目录。'
    if code == 'OUTPUT_BUSY':
        return '请等待其他采集或校正完成，再重试。请勿手动删除锁文件。'
    if code in ('GENERATION_INVALID', 'GENERATION_MISMATCH', 'OBSERVATION_HISTORY_INVALID',
                'LIBRARY_INVALID', 'SCHEMA_INVALID'):
        return '请保留原文件，核对当前指针及相邻运行目录。需要恢复时，请在新目录核验独立备份。'
    if code == 'OUTPUT_CONFLICT' or stage == 'publish':
        return '请检查输出路径、目录写权限与磁盘空间，刷新核对当前运行后再重试。'
    if stage == 'family' or (isinstance(code, str) and code.startswith('FAMILY_')):
        return '请在 Steam 中核对账号和家庭库是否可用，待共享清单稳定后按原范围重试。'
    if code in ('NO_USABLE_SOURCE', 'NO_MEMBERSHIP_SOURCE', 'STRICT_MEMBERSHIP_FAILED',
                'STRICT_SOURCE_FAILED', 'REQUIRED_SOURCE_FAILED'):
        return detail + '请检查网络、数据源配置和 Steam 客户端登录状态，待所需来源可用后按原范围重试。'
    if code in ('NETWORK_UNAVAILABLE', 'CM_UNAVAILABLE', 'STEAM_REQUEST_FAILED',
                'PROXY_CONFIGURATION_INVALID', 'SOURCE_DEADLINE_EXCEEDED') or (
            isinstance(code, str) and (code.startswith('HTTP_') or code.endswith('_TIMEOUT'))):
        return '请检查网络和代理配置，待连接恢复后再试。遇到限流请稍后重试。'
    return '请保留现有文件，核对账号、数据源和输出目录后再重试。'
