# Steam Library Toolkit v1.3.1

## 中文

这次补丁修正了读取游戏库、更新客户端桥接依赖和生成分发包时的几个问题。

- 浏览、补全和重分类会核对当前运行的账号、记录、文件哈希和类型摘要。读取到损坏的运行时，先从对应备份恢复完整的数据目录，再重新操作。
- 商店补全核对返回的 AppID，记录保留值的来源。旧缓存会按新格式重新填充，首次补全可能需要更长时间。
- 调整已复核游戏的 AppID 分类规则。表格和 Markdown 导出可保留带换行或特殊字符的标题。Picker 导出遵从当前筛选。
- 客户端网络请求限制响应体大小，超时和临时错误会释放连接。托管 Node 环境更新先安装到临时目录，模块加载通过后切换并保留旧环境。
- 更新 Python 和 Node 依赖，构建 wheel 时清理包目录中的旧文件。

升级前请备份整个数据目录，包含 `*.current.json`、隐藏的运行目录、个人配置和分类规则。将新 wheel 安装到单独的 Python 3.12+ 环境，在数据副本上重分类并输出到新路径。需要客户端采集时，使用 Node 22 和 `steam-library node --install` 准备独立运行环境。回退时重新使用原版本与升级前的数据备份。收藏计划继续通过导出文件使用。

## English

This patch fixes library reads, client bridge updates and wheel builds. Browsing, enrichment and reclassification verify the account, generation, artifact hashes and type counts. If an existing generation fails verification, restore the complete data directory from its backup.

Store enrichment checks the returned AppID and preserves field provenance. The updated cache format can make the first enrichment slower. Reviewed AppID rules have been updated. Table and Markdown exports handle special characters, and Picker exports follow the active filters. Client requests now bound response size and release connections after errors. Managed Node updates install and probe modules in a temporary directory before switching, keeping the previous runtime for recovery. Python and Node dependencies have been updated and stale package build files are cleared before building a wheel.

Back up the entire data directory, including current pointers, hidden run directories, configuration and personal classification rules. Install the wheel in a separate Python 3.12+ environment. Reclassify a copy of a saved run to a new output path. For client collection, use Node 22 and prepare a separate runtime with `steam-library node --install`. To roll back, use the previous software with its original data backup.
