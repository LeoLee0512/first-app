# Computational Mechanics Solver

当前版本：**v1.6.0** · [本版改动与升级说明](RELEASE_NOTES_v1.6.0.md)

Computational Mechanics Solver 是一个带浏览器建模界面的二维静力学与动力学求解器。Python 服务端负责账户、权限、静力学求解、报告和文件下载；动力学数值核心在浏览器中以纯数值模块运行。

版本唯一来源为 `src/mechanics_mvp/version.py`。`/api/version` 会返回应用版本、真实 Git 提交/构建注入值、真实工作区状态以及静力学/动力学 Schema。

## 当前功能

### 静力学

- 二维梁柱、桁架和刚性单元，`ux`、`uy`、`rz` 自由度。
- 节点荷载、局部均布/线性/多项式荷载、杆中集中力和集中力偶。
- 单端弯矩释放、位移、反力、杆端力、内力图、危险截面和柔度摘要。
- 内力图符号约定：轴力 N 以拉为正；弯矩 M 以杆件下侧（局部 -y 侧）受拉为正；剪力 V 取截面左侧横向力之和。杆端力 `n_i/v_i/m_i` 等是节点作用在杆端上的力，与内力图约定不同。
- 均布力偶 `uniform_moment_local`（强度 `mz`，单位 N·m/m 或 kN·m/m，逆时针为正）：一致节点荷载 [0, −m, 0, 0, +m, 0]，弯矩图叠加 −m·x。
- 倾斜支座：节点 `support_angle`（度，逆时针为正，0 表示地面在节点下方）；约束在支座局部轴上施加，倾斜节点同时输出全局 `fx`、`fy` 反力分量。
- 体系判断：求解结果 `summary.system` 给出 W = 3N − 3m + h − r − c − N_pin（h 为铰接杆端数，c 为耦合平移约束数，N_pin 为全铰节点数）、超静定次数和 unstable / determinate / indeterminate 分类；求解前检查刚度矩阵的秩，秩亏时报错并区分 W > 0 与约束布置不当。
- 弧形、直角、任意形状杆件在前端沿绘制路径离散为多段直杆（子节点 `E1.n1…`、子杆件 `E1.s1…`）后求解，结果按母杆件合并；后端只接受 `frame`、`rigid`、`truss` 直杆。
- 直接读入网页保存的工程时支持 `support.angle`。未离散的曲杆需要先在画布求解入口离散化。二维入口拒绝非零面外荷载。空间支座的 `support_angle` 绕全局 z 轴旋转平移约束。
- 计算书优先使用显式截面模量 `W`，缺省时才估算。荷载点摘要给出本工况总响应与该节点合力或合矩之比。
- “选中隔离体”不再截出子模型单独求解，而是整体求解后只显示所选杆件的位移、反力、切口内力（杆端力）、内力图和危险截面。
- `/api/solve`、`/api/report`、`/api/dynamics-report` 请求体上限 16 MB：超限 413，Content-Length 非法 400，非 JSON 对象 422。
- 工程保存/打开、模型诊断以及 PDF 计算书。
- 节点平移耦合：JSON `couplings` 以 `node_i`、`node_j`、`dofs` 表示，当前支持 `ux`、`uy`；耦合节点各自保留转角和节点荷载，可用于同一铰左右独立施力/力偶。
- 三维空间梁柱后端 `frame3d`：六自由度 `ux/uy/uz/rx/ry/rz`，支持 `frame`、`rigid` 直杆、六分量节点荷载和 `uniform_global` 全局均布荷载。截面通过 `Iy`、`Iz`、`J` 给出双向惯性矩和扭矩常数，未给出 `Iy/Iz` 时沿用 `I`，三维分析必须显式给出 `J`。
- 三维输出包括六分量位移/反力、`N/Vy/Vz/T/My/Mz` 和合成弯曲危险截面。曲线空间杆件需先离散为直杆；当前不支持三维桁架、三维杆端释放、三维节点耦合以及三维组合应力/应变，报告会明确提示最后一项。

### 动力学

- 独立质点和同步二维刚体世界。
- 圆—圆、圆—地面碰撞，恢复系数、静/动摩擦、阻尼、多接触迭代和自适应防穿透子步。
- 真实角度、角速度、角加速度、转动惯量、力矩，以及局部/世界坐标作用点。
- 直线、斜坡、折线、圆弧、Bezier 轨道；质点滑动、实心圆盘滚动、端点事件和离轨状态。
- 重力、电场和二维垂直磁场的常量、时间、空间与时间—空间表达式；表达式使用受控 AST，不执行用户代码。
- 动力学工程 Schema 为 `cms-dynamics-project@2`，保留从 `@1` 的迁移。

### 账户

- 服务器账户、Argon2id 密码、可撤销会话、CSRF/同源检查、登录限速和安全头像存储。
- 所有账户拥有相同的求解与报告能力；只有 `admin` 角色单独标识。v1.5.1 起不再有套餐、权益门控、充值或内部测试通道。
- PINN 求解器仍为**开发中**，界面中保持禁用。

## 用户与技术说明书

仓库只保留一份公开用户与技术说明书：

`web/downloads/computational-mechanics-solver-v1.5.1-manual.pdf`

页面下载地址为 `/downloads/computational-mechanics-solver-v1.5.1-manual.pdf`，覆盖 v1.5.1 的极简双主题工作台、静力学斜支座与混合杆件求解、二维同步刚体接触、约束轨道滚动、受控 AST 变化场、服务器账户安全会话以及实机验证算例。

维护源位于 `docs/manual/v1.5.1/manual-source.md`；生成 DOCX 仅作为本地中间文件，不提交仓库。

## 本地运行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_webapp.py --port 18765
```

打开 `http://127.0.0.1:18765/`。如需局域网访问，可显式增加 `--host 0.0.0.0`；这不会自动创建公网或 HTTPS 服务。

命令行静力学示例：

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m mechanics_mvp examples/cantilever_beam.json
.\.venv\Scripts\python.exe -m mechanics_mvp examples/spatial_bent_frame.json --solver frame3d
```

## Docker

```bash
docker build \
  --build-arg APPLICATION_VERSION=1.5.0 \
  --build-arg GIT_COMMIT="$(git rev-parse HEAD)" \
  --build-arg GIT_DIRTY=false \
  -t computational-mechanics-solver:1.5.0 .

docker run --rm -p 8765:8765 computational-mechanics-solver:1.5.0
```

生产环境还必须配置持久数据库/数据目录、至少 32 字节随机 `CMS_AUTH_SECRET`、`CMS_ENV=production`、`CMS_COOKIE_SECURE=true` 和 HTTPS。完整候选验证、迁移、切换和回滚步骤见 `DEPLOYMENT_HANDOFF_v1.5.0.md`。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests

Get-ChildItem tests\*.test.js | ForEach-Object {
  node $_.FullName
  if ($LASTEXITCODE -ne 0) { throw "JavaScript test failed: $($_.Name)" }
}

Get-ChildItem web\*.js | ForEach-Object {
  node --check $_.FullName
  if ($LASTEXITCODE -ne 0) { throw "JavaScript syntax failed: $($_.Name)" }
}

node tools\physics_validation_metrics.js --json
```

## 安全和适用范围

- `.env.example` 只含开发占位符，不得直接用于生产。
- 不支持的碰撞几何会明确拒绝，不以隐藏近似继续求解。
- 轨道约束对象暂不与自由/接触对象碰撞；离轨后不继续剩余时长的自由飞行。
- 变化场没有声明标量势函数时，不提供势能或机械能守恒结论。
- v1.5.0 不替代安全关键工程的独立复核、法规验算或试验认证。

## 发布状态

本仓库已完成 v1.5.0 发布前本地清理和验证。本流程**不会自动推送 GitHub、不会连接阿里云、不会更新或切换正式容器**。云端部署必须等待人工确认，并严格按 `DEPLOYMENT_HANDOFF_v1.5.0.md` 执行。
