#include "support.hpp"

#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <thread>

#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

namespace tests {
const fs::path repository = MAI_REPOSITORY;
const std::string interpreter = MAI_PYTHON;

void require(bool condition, std::string_view message) {
    if (!condition) throw std::runtime_error(std::string(message));
}

void contains(std::string_view text, std::string_view expected) {
    require(text.find(expected) != text.npos,
            "Expected to find " + std::string(expected) + " in " + std::string(text));
}

std::string read(const fs::path &file) {
    std::ifstream stream(file, std::ios::binary);
    require(stream.is_open(), "Could not open " + file.string());
    return {std::istreambuf_iterator<char>(stream), std::istreambuf_iterator<char>()};
}

void write(const fs::path &file, std::string_view contents) {
    std::ofstream stream(file, std::ios::binary);
    stream.write(contents.data(), static_cast<std::streamsize>(contents.size()));
    stream.close();
    require(static_cast<bool>(stream), "Could not write " + file.string());
}

Temporary::Temporary() {
    auto name = (fs::temp_directory_path() / "mai-ir-tests.XXXXXX").string();
    require(mkdtemp(name.data()) != nullptr, "Could not create temporary directory");
    directory = name;
}

Temporary::~Temporary() {
    std::error_code ignored;
    fs::remove_all(directory, ignored);
}

void CommandResult::success() const {
    require(status == 0, "Command failed with status " + std::to_string(status) + "\n" + err + out);
}

Process::Process(const fs::path &directory, const std::vector<std::string> &args,
                 std::string_view input) : out(directory / "stdout"), err(directory / "stderr") {
    const fs::path in = directory / "stdin";
    write(in, input);
    posix_spawn_file_actions_t files;
    require(posix_spawn_file_actions_init(&files) == 0, "Could not initialize process");
    int result = posix_spawn_file_actions_addopen(&files, STDIN_FILENO, in.c_str(), O_RDONLY, 0);
    if (!result) result = posix_spawn_file_actions_addopen(
        &files, STDOUT_FILENO, out.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (!result) result = posix_spawn_file_actions_addopen(
        &files, STDERR_FILENO, err.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0600);
    std::vector<char *> argv;
    for (const auto &arg : args) argv.push_back(const_cast<char *>(arg.c_str()));
    argv.push_back(nullptr);
    if (!result) result = posix_spawnp(&pid, argv.front(), &files, nullptr, argv.data(), environ);
    posix_spawn_file_actions_destroy(&files);
    require(!result, "Could not start " + args.front() + ": " + std::strerror(result));
}

Process::~Process() {
    if (pid > 0) {
        kill(pid, SIGTERM);
        while (waitpid(pid, nullptr, 0) < 0 && errno == EINTR) {}
    }
}

CommandResult Process::wait() {
    int status = 0;
    pid_t child;
    do {
        child = waitpid(pid, &status, 0);
    } while (child < 0 && errno == EINTR);
    require(child == pid, "Could not wait for child process");
    pid = -1;
    return {WIFEXITED(status) ? WEXITSTATUS(status) : 1, read(out), read(err)};
}

std::string Process::first_line() const {
    using namespace std::chrono_literals;
    for (int attempt = 0; attempt < 100; ++attempt) {
        std::ifstream stream(out);
        std::string line;
        if (std::getline(stream, line) && !line.empty() && !stream.eof()) return line;
        std::this_thread::sleep_for(50ms);
    }
    throw std::runtime_error("Server did not start\n" + read(err));
}

CommandResult python(const fs::path &directory, std::vector<std::string> args,
                     std::string_view input) {
    args.insert(args.begin(), {interpreter, "-B"});
    return Process(directory, args, input).wait();
}

static void python_error() {
    if (PyErr_Occurred()) {
        PyErr_Print();
        throw std::runtime_error("Python raised an exception");
    }
}

Value::Value(PyObject *pointer) : object(pointer) {
    if (!object) {
        python_error();
        throw std::runtime_error("Missing Python value");
    }
}

Value::Value(const Value &value) : Value(Py_NewRef(value.object)) {}

Value &Value::operator=(const Value &value) {
    Py_SETREF(object, Py_NewRef(value.object));
    return *this;
}

Value::~Value() { Py_DECREF(object); }

Value Value::attr(const char *name) const { return Value(PyObject_GetAttrString(object, name)); }

Value Value::get(std::string_view key) const {
    return Value(PyObject_GetItem(object, string(key).raw()));
}

Value Value::get(std::size_t position) const {
    return Value(PySequence_GetItem(object, static_cast<Py_ssize_t>(position)));
}

Value Value::call(std::initializer_list<Value> args) const {
    Value tuple(PyTuple_New(static_cast<Py_ssize_t>(args.size())));
    Py_ssize_t i = 0;
    for (const auto &arg : args) PyTuple_SET_ITEM(tuple.raw(), i++, Py_NewRef(arg.raw()));
    return Value(PyObject_CallObject(object, tuple.raw()));
}

std::string Value::text() const {
    Py_ssize_t size = 0;
    const char *data = PyUnicode_AsUTF8AndSize(object, &size);
    python_error();
    return {data, static_cast<std::size_t>(size)};
}

long Value::integer() const {
    long result = PyLong_AsLong(object);
    python_error();
    return result;
}

double Value::number() const {
    double result = PyFloat_AsDouble(object);
    python_error();
    return result;
}

bool Value::truth() const {
    int result = PyObject_IsTrue(object);
    python_error();
    return result != 0;
}

std::size_t Value::size() const {
    Py_ssize_t result = PyObject_Length(object);
    python_error();
    return static_cast<std::size_t>(result);
}

Value string(std::string_view text) {
    return Value(PyUnicode_FromStringAndSize(text.empty() ? "" : text.data(),
                                            static_cast<Py_ssize_t>(text.size())));
}
Value integer(long number) { return Value(PyLong_FromLong(number)); }
Value dict() { return Value(PyDict_New()); }

Value json(std::string_view payload) {
    return Value(PyImport_ImportModule("json")).attr("loads").call({string(payload)});
}

std::string encode(const Value &value) {
    return Value(PyImport_ImportModule("json")).attr("dumps").call({value}).text();
}

void equals(const Value &actual, const Value &expected) {
    int equal = PyObject_RichCompareBool(actual.raw(), expected.raw(), Py_EQ);
    python_error();
    if (!equal) {
        throw std::runtime_error("Expected " + Value(PyObject_Repr(expected.raw())).text() +
                                 ", got " + Value(PyObject_Repr(actual.raw())).text());
    }
}

void equals_json(const Value &actual, std::string_view expected) {
    equals(actual, json(expected));
}

Scope::Scope() : globals(dict()) {
    set("__name__", string("mai_cpp_test_scope"));
}

Scope::Scope(const fs::path &source) : Scope() {
    set("__file__", string(source.string()));
    exec(read(source).c_str());
}

void Scope::set(const char *name, const Value &value) {
    PyDict_SetItemString(globals.raw(), name, value.raw());
    python_error();
}

Value Scope::get(std::string_view name) const { return globals.get(name); }

void Scope::exec(const char *code) {
    Value result(PyRun_String(code, Py_file_input, globals.raw(), globals.raw()));
}

Value Scope::eval(const char *expression) const {
    return Value(PyRun_String(expression, Py_eval_input, globals.raw(), globals.raw()));
}
}  // namespace tests

int main(int argc, char *argv[]) {
    if (argc != 2) return EXIT_FAILURE;
    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    config.write_bytecode = 0;
    auto status = PyConfig_SetBytesString(&config, &config.program_name, tests::interpreter.c_str());
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) Py_ExitStatusException(status);

    int result = EXIT_SUCCESS;
    try {
        const std::string_view name = argv[1];
        if (name.substr(0, 5) == "lab1." || name.substr(0, 5) == "lab2.") tests::crawler(name);
        else if (name.substr(0, 5) == "lab7." || name.substr(0, 5) == "lab8.") tests::search_cli(name);
        else tests::analysis(name);
    } catch (const std::exception &error) {
        std::cerr << argv[1] << ": " << error.what() << '\n';
        result = EXIT_FAILURE;
    }
    Py_FinalizeEx();
    return result;
}
