// The bridge (ADR-0052) against a local stand-in for `obd2tool relay` and a fake Bluetooth adapter.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:obd2tool_app/bridge.dart';
import 'package:obd2tool_app/main.dart';
import 'package:obd2tool_app/phone.dart';

import 'widget_test.dart' show FakeApi;

/// Answers each command line like an ELM327 would (synthetic, not a real adapter).
class FakeBt implements BtLink {
  final _data = StreamController<Uint8List>.broadcast();
  final written = <int>[];
  bool connected = false;
  String? failConnect;

  @override
  Future<bool> permission() async => true;
  @override
  Future<List<PairedDevice>> paired() async => const [PairedDevice('OBDII', '00:11:22:33:44:55')];
  @override
  Future<void> connect(String address) async {
    if (failConnect != null) throw Exception(failConnect);
    connected = true;
  }

  @override
  Future<void> write(Uint8List data) async {
    written.addAll(data);
    if (data.contains(13)) _data.add(Uint8List.fromList(utf8.encode('ELM327 v1.5\r\r>')));
  }

  @override
  Future<void> disconnect() async => connected = false;
  @override
  Stream<Uint8List> get data => _data.stream;
  void drop() => _data.close();
}

Future<(ServerSocket, Future<Socket>)> fakeRelay({Map<String, Object> reply = const {'ok': true}}) async {
  final srv = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
  final conn = Completer<Socket>();
  srv.listen((s) {
    s.write('${jsonEncode(reply)}\n');
    conn.complete(s);
  });
  return (srv, conn.future);
}

void main() {
  test('passes bytes both ways after the hello', () async {
    final (srv, connFuture) = await fakeRelay();
    final bt = FakeBt();
    final bridge = Bridge(bt, onChange: () {}, dial: (h, p) => Socket.connect(h, srv.port));
    final fromPhone = <int>[];
    final gotAnswer = Completer<void>();
    final started = bridge.start(const PairedDevice('OBDII', 'x'), '127.0.0.1');
    final relaySide = await connFuture;
    relaySide.listen((d) {
      fromPhone.addAll(d);
      if (utf8.decode(fromPhone, allowMalformed: true).contains('>')) gotAnswer.complete();
    });
    await started;
    expect(bridge.state, BridgeState.bridging);
    relaySide.add(utf8.encode('ATI\r'));
    await gotAnswer.future.timeout(const Duration(seconds: 5));
    final text = utf8.decode(fromPhone);
    expect(text.split('\n').first, '{"hello":"obd2tool-phone","adapter":"OBDII"}');
    expect(text, endsWith('ELM327 v1.5\r\r>'));
    expect(utf8.decode(bt.written), 'ATI\r');
    expect(bridge.toAdapter, 4);

    bt.drop();
    await Future.delayed(const Duration(milliseconds: 50));
    expect(bridge.state, BridgeState.failed);
    expect(bridge.error, 'the adapter link closed');
    expect(bt.connected, isFalse);
    await srv.close();
  });

  test('a refusal from the relay stops the bridge', () async {
    final (srv, _) = await fakeRelay(reply: {'ok': false, 'error': 'another phone is connected'});
    final bt = FakeBt();
    final bridge = Bridge(bt, onChange: () {}, dial: (h, p) => Socket.connect(h, srv.port));
    await bridge.start(const PairedDevice('OBDII', 'x'), '127.0.0.1');
    expect(bridge.state, BridgeState.failed);
    expect(bridge.error, 'another phone is connected');
    expect(bt.connected, isFalse);
    await srv.close();
  });

  test('an adapter that will not connect', () async {
    final bt = FakeBt()..failConnect = 'read failed, socket might closed';
    final bridge = Bridge(bt, onChange: () {}, dial: (h, p) => throw StateError('not dialled'));
    await bridge.start(const PairedDevice('OBDII', 'x'), '127.0.0.1');
    expect(bridge.state, BridgeState.failed);
    expect(bridge.error, 'read failed, socket might closed');
  });

  testWidgets('the phone screen lists the paired adapter', (tester) async {
    await tester.pumpWidget(Obd2ToolApp(home: PhoneHome(bt: FakeBt(), apiFor: (_) => FakeApi())));
    await tester.pumpAndSettle();
    expect(find.text('OBDII  00:11:22:33:44:55'), findsOneWidget);
    expect(find.text('Not connected'), findsOneWidget);
    await tester.tap(find.text('Scan'));
    await tester.pumpAndSettle();
    expect(find.text('Set the workstation address on the Adapter tab'), findsOneWidget);
  });
}
