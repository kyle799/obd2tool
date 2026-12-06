import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:obd2tool_app/api.dart';
import 'package:obd2tool_app/main.dart';

// Synthetic output: not from any car.
class FakeApi implements Api {
  bool sim;
  String? adapter;
  final started = <Map<String, Object?>>[];
  final List<String> output;
  FakeApi({this.sim = false, this.adapter = '/dev/obd', this.output = const ['P0300 synthetic code']});

  @override
  Future<Health> health() async => Health('0.1.0', sim, adapter, false);
  @override
  Future<Catalog> catalog() async => Catalog([
        CommandInfo('dtc', 'Trouble codes', 'codes', false, false),
        CommandInfo('visit', 'Car visit', 'visit', true, false),
      ], [
        'audi-q7-2009',
        'sim-practice'
      ]);
  @override
  Future<int> start(String command, {String? vehicle, int? count, bool practice = false}) async {
    started.add({'command': command, 'vehicle': vehicle, 'count': count, if (practice) 'practice': true});
    return 1;
  }

  @override
  Future<RunChunk> poll(int id, int from) async => RunChunk(output.sublist(from), output.length, true, 0);
  @override
  Future<void> stop(int id) async {}
  @override
  Future<void> restart() async {}
}

Future<void> runAndPoll(WidgetTester tester, String name) async {
  await tester.tap(find.byKey(Key('run-$name')));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 400));
  await tester.pump();
}

void main() {
  testWidgets('shows the adapter state and runs a command', (tester) async {
    final api = FakeApi();
    await tester.pumpWidget(Obd2ToolApp(home: ScanScreen(api: api)));
    await tester.pumpAndSettle();
    expect(find.text('Adapter ready'), findsOneWidget);
    expect(find.text('Battle Station'), findsNothing);

    await runAndPoll(tester, 'dtc');
    expect(api.started.single['command'], 'dtc');
    expect(find.text('P0300 synthetic code'), findsOneWidget);
    expect(find.text('Trouble codes: finished'), findsOneWidget);
  });

  testWidgets('visit sends the chosen vehicle', (tester) async {
    final api = FakeApi();
    await tester.pumpWidget(Obd2ToolApp(home: ScanScreen(api: api)));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const Key('run-visit')));
    await runAndPoll(tester, 'visit');
    expect(api.started.single, {'command': 'visit', 'vehicle': 'audi-q7-2009', 'count': null});
  });

  testWidgets('practice mode and the Battle Station button', (tester) async {
    await tester.pumpWidget(Obd2ToolApp(home: ScanScreen(api: FakeApi(sim: true), battleStationUrl: 'https://example.invalid')));
    await tester.pumpAndSettle();
    expect(find.text('Practice car'), findsOneWidget);
    expect(find.text('Battle Station'), findsOneWidget);
  });

  testWidgets('no adapter: only the practice car runs', (tester) async {
    final api = FakeApi(adapter: null);
    await tester.pumpWidget(Obd2ToolApp(home: ScanScreen(api: api)));
    await tester.pumpAndSettle();
    expect(find.text('No adapter'), findsOneWidget);
    await tester.tap(find.byKey(const Key('run-dtc')));
    await tester.pump();
    expect(api.started, isEmpty);
    await tester.tap(find.byKey(const Key('practice')));
    await tester.pump();
    await runAndPoll(tester, 'dtc');
    expect(api.started.single, {'command': 'dtc', 'vehicle': null, 'count': null, 'practice': true});
  });
}
