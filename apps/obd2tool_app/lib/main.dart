// obd2tool app (ADR-0051). Linux: a full-screen scan screen over `obd2tool serve` on this machine.
//   OBD2TOOL_API     the server (default http://127.0.0.1:8765)
//   OBD2TOOL_BS_URL  Battle Station's address; the button shows only when it is set
// Android (ADR-0052): the Adapter tab bridges a paired ELM327 to the workstation's relay; the Scan tab is
// the same scan screen against the workstation's `obd2tool serve`, over the tailnet.
import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';

import 'api.dart';
import 'bridge.dart';
import 'phone.dart';

void main() {
  if (Platform.isAndroid) {
    runApp(Obd2ToolApp(
        home: PhoneHome(bt: PlatformBtLink(), apiFor: (ws) => HttpApi(Uri.parse('http://$ws:8765')))));
    return;
  }
  final env = Platform.environment;
  final api = HttpApi(Uri.parse(env['OBD2TOOL_API'] ?? 'http://127.0.0.1:8765'));
  runApp(Obd2ToolApp(home: ScanScreen(api: api, battleStationUrl: env['OBD2TOOL_BS_URL'])));
}

class Obd2ToolApp extends StatelessWidget {
  final Widget home;
  const Obd2ToolApp({super.key, required this.home});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'obd2tool',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(
          colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFFE8A33D), brightness: Brightness.dark),
          useMaterial3: true,
        ),
        home: home,
      );
}

class ScanScreen extends StatefulWidget {
  final Api api;
  final String? battleStationUrl;
  final Duration pollEvery;
  const ScanScreen(
      {super.key, required this.api, this.battleStationUrl, this.pollEvery = const Duration(milliseconds: 300)});

  @override
  State<ScanScreen> createState() => _ScanScreenState();
}

class _ScanScreenState extends State<ScanScreen> {
  Health? _health;
  Catalog? _catalog;
  String? _error;
  String? _vehicle;
  int _liveCount = 30;
  bool _practice = false;
  int? _runId;
  String? _runLabel;
  int _next = 0;
  int? _exitCode;
  bool _polling = false;
  final List<String> _lines = [];
  final ScrollController _scroll = ScrollController();
  Timer? _poller;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  @override
  void dispose() {
    _poller?.cancel();
    _scroll.dispose();
    super.dispose();
  }

  bool get _running => _runId != null && _exitCode == null;

  Future<void> _refresh() async {
    try {
      final health = await widget.api.health();
      final catalog = _catalog ?? await widget.api.catalog();
      if (!mounted) return;
      setState(() {
        _health = health;
        _catalog = catalog;
        _vehicle ??= catalog.vehicles.isEmpty ? null : catalog.vehicles.first;
        _error = null;
      });
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _run(CommandInfo cmd) async {
    try {
      final id = await widget.api.start(cmd.name,
          vehicle: cmd.needsVehicle ? _vehicle : null,
          count: cmd.takesCount ? _liveCount : null,
          practice: _practice);
      setState(() {
        _runId = id;
        _runLabel = cmd.label;
        _next = 0;
        _exitCode = null;
        _lines.clear();
        _error = null;
      });
      _poller?.cancel();
      _poller = Timer.periodic(widget.pollEvery, (_) => _poll());
    } catch (e) {
      setState(() => _error = e.toString());
    }
  }

  Future<void> _poll() async {
    final id = _runId;
    if (id == null || _polling) return;
    _polling = true;
    try {
      final chunk = await widget.api.poll(id, _next);
      if (!mounted) return;
      setState(() {
        _lines.addAll(chunk.lines);
        _next = chunk.next;
        if (chunk.done) {
          _exitCode = chunk.exitCode ?? -1;
          _poller?.cancel();
          _poller = null;
        }
      });
      if (chunk.lines.isNotEmpty) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (_scroll.hasClients) _scroll.jumpTo(_scroll.position.maxScrollExtent);
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      _polling = false;
    }
  }

  Future<void> _stop() async {
    final id = _runId;
    if (id == null) return;
    try {
      await widget.api.stop(id);
    } catch (e) {
      setState(() => _error = e.toString());
    }
  }

  // The server exits and its service starts it again, picking up an adapter plugged in since.
  Future<void> _findAdapter() async {
    try {
      await widget.api.restart();
    } catch (e) {
      setState(() => _error = e.toString());
      return;
    }
    setState(() => _health = null);
    for (var i = 0; i < 30 && mounted; i++) {
      await Future.delayed(const Duration(seconds: 1));
      await _refresh();
      if (_health != null) return;
    }
  }

  void _openBattleStation() {
    final url = widget.battleStationUrl;
    if (url != null) Process.run('xdg-open', [url]);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(
        title: const Text('obd2tool'),
        actions: [
          _StatusChip(health: _health),
          IconButton(tooltip: 'Check again', icon: const Icon(Icons.refresh), onPressed: _refresh),
          TextButton.icon(
              onPressed: _running ? null : _findAdapter, icon: const Icon(Icons.usb), label: const Text('Find adapter')),
          if (widget.battleStationUrl != null)
            TextButton.icon(
                onPressed: _openBattleStation, icon: const Icon(Icons.dashboard), label: const Text('Battle Station')),
          const SizedBox(width: 8),
        ],
      ),
      body: Column(children: [
        if (_error != null)
          MaterialBanner(
            content: Text(_error!),
            leading: const Icon(Icons.error_outline),
            actions: [TextButton(onPressed: _refresh, child: const Text('Retry'))],
          ),
        Expanded(
          child: LayoutBuilder(
            builder: (context, box) => box.maxWidth >= 700
                ? Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    SizedBox(width: 340, child: _commands(theme)),
                    const VerticalDivider(width: 1),
                    Expanded(child: _output(theme)),
                  ])
                : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    Expanded(flex: 2, child: _commands(theme)),
                    const Divider(height: 1),
                    Expanded(flex: 3, child: _output(theme)),
                  ]),
          ),
        ),
      ]),
    );
  }

  Widget _commands(ThemeData theme) {
    final catalog = _catalog;
    if (catalog == null) return const Center(child: Text('Waiting for obd2tool serve...'));
    return ListView(padding: const EdgeInsets.all(12), children: [
      if (!(_health?.sim ?? false))
        SwitchListTile(
          key: const Key('practice'),
          title: const Text('Practice car'),
          subtitle: const Text('The built-in simulated car: no adapter, no vehicle'),
          value: _practice,
          onChanged: _running ? null : (v) => setState(() => _practice = v),
        ),
      for (final cmd in catalog.commands)
        Card(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(cmd.label, style: theme.textTheme.titleMedium),
              Text(cmd.about, style: theme.textTheme.bodySmall),
              if (cmd.needsVehicle)
                DropdownButton<String>(
                  isExpanded: true,
                  value: _vehicle,
                  items: [for (final v in catalog.vehicles) DropdownMenuItem(value: v, child: Text(v))],
                  onChanged: _running ? null : (v) => setState(() => _vehicle = v),
                ),
              if (cmd.takesCount)
                Row(children: [
                  const Text('Readings'),
                  Expanded(
                    child: Slider(
                      value: _liveCount.toDouble(),
                      min: 5,
                      max: 300,
                      divisions: 59,
                      label: '$_liveCount',
                      onChanged: _running ? null : (v) => setState(() => _liveCount = v.round()),
                    ),
                  ),
                  Text('$_liveCount'),
                ]),
              const SizedBox(height: 8),
              FilledButton(
                key: Key('run-${cmd.name}'),
                onPressed: _running || _health == null || (_health!.adapter == null && !_practice && !_health!.sim)
                    ? null
                    : () => _run(cmd),
                child: Text('Run ${cmd.label.toLowerCase()}'),
              ),
            ]),
          ),
        ),
    ]);
  }

  Widget _output(ThemeData theme) {
    final status = _runLabel == null
        ? 'Nothing run yet'
        : _running
            ? '$_runLabel: running'
            : '$_runLabel: finished${_exitCode == 0 ? '' : ' (exit $_exitCode)'}';
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 8, 8),
        child: Row(children: [
          Expanded(child: Text(status, key: const Key('run-status'), style: theme.textTheme.titleSmall)),
          if (_running) OutlinedButton.icon(onPressed: _stop, icon: const Icon(Icons.stop), label: const Text('Stop')),
        ]),
      ),
      Expanded(
        child: Container(
          color: Colors.black,
          padding: const EdgeInsets.all(12),
          child: SelectionArea(
            child: ListView.builder(
              controller: _scroll,
              itemCount: _lines.length,
              itemBuilder: (_, i) => Text(_lines[i],
                  style: const TextStyle(fontFamily: 'monospace', fontSize: 14, color: Color(0xFFE0E0E0))),
            ),
          ),
        ),
      ),
    ]);
  }
}

class _StatusChip extends StatelessWidget {
  final Health? health;
  const _StatusChip({required this.health});

  @override
  Widget build(BuildContext context) {
    final h = health;
    final (text, color) = h == null
        ? ('Not connected', Colors.red)
        : h.sim
            ? ('Practice car', Colors.blue)
            : h.adapter == null
                ? ('No adapter', Colors.orange)
                : ('Adapter ready', Colors.green);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 8),
      child: Chip(avatar: Icon(Icons.circle, size: 12, color: color), label: Text(text)),
    );
  }
}
