// The phone's screens (ADR-0052): Adapter (the Bluetooth bridge to the relay) and Scan (the scan screen
// against `obd2tool serve` on the workstation, over the tailnet).
import 'package:flutter/material.dart';

import 'api.dart';
import 'bridge.dart';
import 'main.dart';

/// The workstation's tailnet address, set at build time (`--dart-define=OBD2TOOL_WORKSTATION=...`, never
/// committed) and changeable on the Adapter screen.
const defaultWorkstation = String.fromEnvironment('OBD2TOOL_WORKSTATION');

class PhoneHome extends StatefulWidget {
  final BtLink bt;
  final Api Function(String workstation) apiFor;
  const PhoneHome({super.key, required this.bt, required this.apiFor});

  @override
  State<PhoneHome> createState() => _PhoneHomeState();
}

class _PhoneHomeState extends State<PhoneHome> {
  bool _gone = false;
  late final Bridge bridge = Bridge(widget.bt, onChange: () {
    if (mounted && !_gone) setState(() {});
  });
  late final TextEditingController workstation = TextEditingController(text: defaultWorkstation);
  List<PairedDevice>? devices;
  PairedDevice? chosen;
  String? listError;
  int tab = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _gone = true;
    bridge.stop();
    workstation.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      if (!await widget.bt.permission()) {
        setState(() => listError = 'Bluetooth permission not given');
        return;
      }
      final list = await widget.bt.paired();
      setState(() {
        devices = list;
        listError = list.isEmpty ? 'No paired devices: pair the ELM327 in Android\'s Bluetooth settings' : null;
        chosen ??= list.where((d) => d.name.toUpperCase().contains('OBD')).firstOrNull ??
            (list.isEmpty ? null : list.first);
      });
    } catch (e) {
      setState(() => listError = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final ws = workstation.text.trim();
    return Scaffold(
      body: SafeArea(
        child: IndexedStack(index: tab, children: [
          _adapter(context),
          ws.isEmpty
              ? const Center(child: Text('Set the workstation address on the Adapter tab'))
              : ScanScreen(key: ValueKey(ws), api: widget.apiFor(ws)),
        ]),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: tab,
        onDestinationSelected: (i) => setState(() => tab = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.bluetooth), label: 'Adapter'),
          NavigationDestination(icon: Icon(Icons.search), label: 'Scan'),
        ],
      ),
    );
  }

  Widget _adapter(BuildContext context) {
    final theme = Theme.of(context);
    final busy = bridge.state == BridgeState.connectingAdapter || bridge.state == BridgeState.connectingRelay;
    final on = bridge.state == BridgeState.bridging;
    final (status, color) = switch (bridge.state) {
      BridgeState.idle => ('Not connected', Colors.grey),
      BridgeState.connectingAdapter => ('Connecting to ${bridge.adapterName}...', Colors.amber),
      BridgeState.connectingRelay => ('Connecting to the workstation...', Colors.amber),
      BridgeState.bridging => ('Connected: ${bridge.adapterName} to the workstation', Colors.green),
      BridgeState.failed => ('Stopped: ${bridge.error}', Colors.red),
    };
    return ListView(padding: const EdgeInsets.all(16), children: [
      Text('Adapter', style: theme.textTheme.headlineSmall),
      const SizedBox(height: 12),
      TextField(
        controller: workstation,
        enabled: !on && !busy,
        keyboardType: TextInputType.url,
        decoration: const InputDecoration(labelText: 'Workstation (tailnet address)', border: OutlineInputBorder()),
        onChanged: (_) => setState(() {}),
      ),
      const SizedBox(height: 12),
      if (devices != null && devices!.isNotEmpty)
        DropdownButtonFormField<String>(
          initialValue: chosen?.address,
          decoration: const InputDecoration(labelText: 'Paired ELM327', border: OutlineInputBorder()),
          items: [
            for (final d in devices!) DropdownMenuItem(value: d.address, child: Text('${d.name}  ${d.address}'))
          ],
          onChanged: on || busy
              ? null
              : (a) => setState(() => chosen = devices!.firstWhere((d) => d.address == a)),
        ),
      if (listError != null)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Row(children: [
            Expanded(child: Text(listError!)),
            TextButton(onPressed: _load, child: const Text('Check again')),
          ]),
        ),
      const SizedBox(height: 16),
      Card(
        child: ListTile(
          leading: Icon(Icons.circle, color: color),
          title: Text(status, key: const Key('bridge-status')),
          subtitle: on || bridge.toAdapter + bridge.fromAdapter > 0
              ? Text('to the adapter ${bridge.toAdapter} bytes, from it ${bridge.fromAdapter} bytes')
              : null,
        ),
      ),
      const SizedBox(height: 8),
      if (on || busy)
        OutlinedButton.icon(
            onPressed: bridge.stop, icon: const Icon(Icons.link_off), label: const Text('Disconnect'))
      else
        FilledButton.icon(
          key: const Key('bridge-connect'),
          onPressed: chosen == null || workstation.text.trim().isEmpty
              ? null
              : () => bridge.start(chosen!, workstation.text.trim()),
          icon: const Icon(Icons.link),
          label: const Text('Connect'),
        ),
      const SizedBox(height: 16),
      Text('While connected, the workstation reaches the car through this phone. Keep the app open.',
          style: theme.textTheme.bodySmall),
    ]);
  }
}
