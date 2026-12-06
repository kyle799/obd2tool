// The phone as the adapter's Bluetooth bridge (ADR-0052): bytes from the ELM327 go to `obd2tool relay` on the
// workstation and back, unread and unchanged. The tool on the workstation decides what is sent.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';

class PairedDevice {
  final String name, address;
  const PairedDevice(this.name, this.address);
}

/// The Bluetooth side; tests give a fake.
abstract class BtLink {
  Future<bool> permission();
  Future<List<PairedDevice>> paired();
  Future<void> connect(String address);
  Future<void> write(Uint8List data);
  Future<void> disconnect();
  Stream<Uint8List> get data;
}

/// Android: MainActivity.kt over "obd2tool/bt".
class PlatformBtLink implements BtLink {
  static const _m = MethodChannel('obd2tool/bt');
  static const _e = EventChannel('obd2tool/bt/data');

  @override
  Future<bool> permission() async => await _m.invokeMethod<bool>('permission') ?? false;

  @override
  Future<List<PairedDevice>> paired() async {
    final list = await _m.invokeListMethod<Map>('paired') ?? [];
    return [for (final d in list) PairedDevice(d['name'] as String, d['address'] as String)];
  }

  @override
  Future<void> connect(String address) => _m.invokeMethod('connect', {'address': address});

  @override
  Future<void> write(Uint8List data) => _m.invokeMethod('write', {'data': data});

  @override
  Future<void> disconnect() => _m.invokeMethod('disconnect');

  @override
  Stream<Uint8List> get data => _e.receiveBroadcastStream().map((e) => e as Uint8List);
}

enum BridgeState { idle, connectingAdapter, connectingRelay, bridging, failed }

const relayPort = 8766;

class Bridge {
  final BtLink bt;
  final Future<Socket> Function(String host, int port) dial;
  final void Function() onChange;

  BridgeState state = BridgeState.idle;
  String? error;
  String? adapterName;
  int toAdapter = 0, fromAdapter = 0;

  Socket? _socket;
  StreamSubscription? _btSub, _sockSub;

  Bridge(this.bt, {required this.onChange, Future<Socket> Function(String, int)? dial})
      : dial = dial ?? ((h, p) => Socket.connect(h, p, timeout: const Duration(seconds: 8)));

  void _set(BridgeState s, [String? err]) {
    state = s;
    error = err;
    onChange();
  }

  /// Adapter first (Bluetooth), then the relay; then bytes both ways until either side ends.
  Future<void> start(PairedDevice device, String workstation) async {
    await stop();
    adapterName = device.name;
    toAdapter = fromAdapter = 0;
    try {
      _set(BridgeState.connectingAdapter);
      await bt.connect(device.address);
      _set(BridgeState.connectingRelay);
      final sock = await dial(workstation, relayPort);
      _socket = sock;
      sock.add(utf8.encode('${jsonEncode({'hello': 'obd2tool-phone', 'adapter': device.name})}\n'));
      final reply = Completer<Map<String, dynamic>>();
      final pending = <int>[];
      _sockSub = sock.listen((chunk) {
        if (!reply.isCompleted) {
          pending.addAll(chunk);
          final nl = pending.indexOf(10);
          if (nl < 0) return;
          try {
            reply.complete(jsonDecode(utf8.decode(pending.sublist(0, nl))) as Map<String, dynamic>);
          } catch (_) {
            reply.complete({'ok': false, 'error': 'the relay answered something else'});
          }
          final rest = pending.sublist(nl + 1);
          if (rest.isNotEmpty) _toAdapter(Uint8List.fromList(rest));
          return;
        }
        _toAdapter(chunk);
      }, onError: (e) => _fail('relay: $e'), onDone: () => _fail('the relay closed the connection'));
      final r = await reply.future.timeout(const Duration(seconds: 10));
      if (r['ok'] != true) throw Exception(r['error'] ?? 'the relay refused');
      _btSub = bt.data.listen((chunk) {
        fromAdapter += chunk.length;
        _socket?.add(chunk);
        onChange();
      }, onError: (e) => _fail('adapter: $e'), onDone: () => _fail('the adapter link closed'));
      _set(BridgeState.bridging);
    } catch (e) {
      await _fail(e is PlatformException ? (e.message ?? e.code) : e.toString().replaceFirst('Exception: ', ''));
    }
  }

  void _toAdapter(Uint8List chunk) {
    toAdapter += chunk.length;
    bt.write(chunk).catchError((e) => _fail('adapter: $e'));
    onChange();
  }

  Future<void> _fail(String why) async {
    if (state == BridgeState.idle) return;
    await _close();
    _set(BridgeState.failed, why);
  }

  Future<void> _close() async {
    await _btSub?.cancel();
    await _sockSub?.cancel();
    _btSub = _sockSub = null;
    _socket?.destroy();
    _socket = null;
    try {
      await bt.disconnect();
    } catch (_) {}
  }

  Future<void> stop() async {
    final was = state;
    state = BridgeState.idle;
    if (was != BridgeState.idle) await _close();
    error = null;
    onChange();
  }
}
