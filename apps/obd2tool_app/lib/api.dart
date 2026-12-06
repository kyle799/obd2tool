// Client for `obd2tool serve` (ADR-0051, src/obd2tool/serve.py). dart:io only: no packages.
import 'dart:convert';
import 'dart:io';

class Health {
  final String version;
  final bool sim;
  final String? adapter;
  final bool busy;
  Health(this.version, this.sim, this.adapter, this.busy);
  factory Health.fromJson(Map<String, dynamic> j) =>
      Health(j['version'] as String, j['sim'] as bool, j['adapter'] as String?, j['busy'] as bool);
}

class CommandInfo {
  final String name, label, about;
  final bool needsVehicle, takesCount;
  CommandInfo(this.name, this.label, this.about, this.needsVehicle, this.takesCount);
  factory CommandInfo.fromJson(Map<String, dynamic> j) => CommandInfo(j['name'] as String, j['label'] as String,
      j['about'] as String, j['needs_vehicle'] as bool, j['takes_count'] as bool);
}

class Catalog {
  final List<CommandInfo> commands;
  final List<String> vehicles;
  Catalog(this.commands, this.vehicles);
}

class RunChunk {
  final List<String> lines;
  final int next;
  final bool done;
  final int? exitCode;
  RunChunk(this.lines, this.next, this.done, this.exitCode);
}

class ApiError implements Exception {
  final String message;
  ApiError(this.message);
  @override
  String toString() => message;
}

/// What the screens need from the server; tests give a fake.
abstract class Api {
  Future<Health> health();
  Future<Catalog> catalog();
  Future<int> start(String command, {String? vehicle, int? count, bool practice = false});
  Future<RunChunk> poll(int id, int from);
  Future<void> stop(int id);
  Future<void> restart();
}

class HttpApi implements Api {
  final Uri base;
  final HttpClient _client = HttpClient()..connectionTimeout = const Duration(seconds: 3);
  HttpApi(this.base);

  Future<Map<String, dynamic>> _call(String method, String path, [Map<String, dynamic>? body]) async {
    final HttpClientRequest req;
    try {
      req = await _client.openUrl(method, base.resolve(path));
      if (body != null) {
        req.headers.contentType = ContentType.json;
        req.write(jsonEncode(body));
      }
    } on SocketException {
      throw ApiError('obd2tool serve is not running at $base');
    }
    final resp = await req.close();
    final text = await resp.transform(utf8.decoder).join();
    final data = text.isEmpty ? <String, dynamic>{} : jsonDecode(text) as Map<String, dynamic>;
    if (resp.statusCode >= 400) throw ApiError(data['error'] as String? ?? 'HTTP ${resp.statusCode}');
    return data;
  }

  @override
  Future<Health> health() async => Health.fromJson(await _call('GET', '/api/health'));

  @override
  Future<Catalog> catalog() async {
    final j = await _call('GET', '/api/commands');
    return Catalog([for (final c in j['commands'] as List) CommandInfo.fromJson(c as Map<String, dynamic>)],
        [for (final v in j['vehicles'] as List) v as String]);
  }

  @override
  Future<int> start(String command, {String? vehicle, int? count, bool practice = false}) async {
    final j = await _call('POST', '/api/runs', {
      'command': command,
      if (practice) 'practice': true,
      'vehicle': ?vehicle,
      'count': ?count,
    });
    return j['id'] as int;
  }

  @override
  Future<RunChunk> poll(int id, int from) async {
    final j = await _call('GET', '/api/runs/$id?from=$from');
    return RunChunk([for (final l in j['lines'] as List) l as String], j['next'] as int, j['done'] as bool,
        j['exit_code'] as int?);
  }

  @override
  Future<void> stop(int id) => _call('POST', '/api/runs/$id/stop', {});

  @override
  Future<void> restart() => _call('POST', '/api/restart', {});
}
