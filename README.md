# 针窗 · 工装租赁样本时点拼接

石岸的登高工装租赁组希望知道哪些报价兑换后能准时归还。维修台、仓库交接台和归还台各自记时间，纸质归还单往往在半天后才补录。针窗保存报价时已知的特征版本，按明确的借次与交接凭证拼接标签，并保留不同观察日的训练快照。

## 运行

在目录下使用 Python 3.11.2。业务和回归测试均用标准库。

```sh
python3 -m unittest
python3 -m app demo
python3 -m app seed
python3 -m app call quote-features --body '{"quote":"QUOTE-ASH"}'
python3 -m app call quote-training-label --body '{"quote":"QUOTE-ASH","as_of":"2026-04-17T12:30:00Z"}'
docker compose up --build --wait
```

`python3 -m app api` 默认监听 8000。Docker 端口覆盖见 [.env.example](.env.example)。HTTP 登录走 `POST /session`，调用走 `POST /commands/操作名`。示例账号 viewer / viewer-demo、operator / operator-demo、admin / admin-demo。部署时请设置自己的口令和签名密钥。

| 角色 | 可以操作 |
|---|---|
| 柜台人员 | 查看报价、时点特征、标签窗口和来源水位 |
| 租赁运营 | 登记租赁和报价，提交特征和设备事件，比对及下载训练数据 |
| 样本负责人 | 审核特征契约，签发来源水位和训练快照 |

虚构的 4 月 17 日，清晨的报价读取 5 分钟的柜台排队估计，新报价改用 75 秒。客户采用后者。午间仓库登记同一台设备再次借出并归还，不能给第一次借用填标签。两路水位闭合后第一次借用暂记未及时归还。下午补录当日上午的有效归还单，第二个导出快照把第一次借用标为准时，旧快照保留原值，两个快照都使用报价时的 75 秒。

- [时点特征与输入契约](docs/feature-visibility.md)
- [事件水位与快照修订](docs/sample-exports.md)
- [柜台排队票与租赁报价](docs/queue-wait.md)
- [HTTP](docs/http.md)
- [持久化](docs/persistence.md)
- [恢复](docs/recovery.md)
- [本地运行](docs/operating.md)
- [权限](docs/roles.md)

`domain/` 包含业务模块及 SQLite 迁移。虚构样本在 `fixtures/`。`app.py` 和 `runtime/` 启动服务与后台核对。MIT 许可，见 [LICENSE](LICENSE)。
