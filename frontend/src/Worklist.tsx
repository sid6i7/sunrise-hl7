import { Equal, Search } from "lucide-react";
import { useState } from "react";

import type { Order } from "./api";
import { age, birthDate, dateTime, sexName } from "./format";
import { LinkedProcedure, Mapping, ReportsToCheck, type Undone } from "./Mapping";
import { Report } from "./Report";
import {
  Badge, Drawer, DuplicateBadge, Empty, Facts, Filter, Loading, MappingBadge, OrderStatus, PatientBadge, Priority, RepeatBadge,
} from "./ui";

const PAGE = 25;
type View = "Scheduled" | "Reported" | "Cancelled" | "All";

export function Worklist(props: { orders: Order[] | null; openId: number | null; refresh: () => void }) {
  const { orders, openId } = props;
  const [search, setSearch] = useState("");
  const [view, setView] = useState<View>("Scheduled");
  const [limit, setLimit] = useState(PAGE);
  if (!orders) return <Loading />;
  if (orders.length === 0) {
    return <Empty title="No orders yet">New orders appear here as soon as a hospital sends them.</Empty>;
  }

  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const found = orders.filter((order) => {
    const text = [order.patient.name, order.patient.mrn, order.number, order.procedure, order.modality].join(" ");
    return words.every((word) => text.toLowerCase().includes(word));
  });
  // The numbers follow the search, so they show which list a patient is in.
  const inView = (name: View) => found.filter((order) => name === "All" || order.status === name);
  const rows = inView(view);
  const manyHospitals = new Set(orders.map((order) => order.hospital)).size > 1;
  const selected = orders.find((order) => order.id === openId);

  return (
    <>
      <div className="toolbar">
        <Filter<View>
          label="Filter orders"
          options={[
            { value: "Scheduled", label: "To report", count: inView("Scheduled").length },
            { value: "Reported", label: "Reported", count: inView("Reported").length },
            { value: "Cancelled", label: "Cancelled", count: inView("Cancelled").length },
            { value: "All", label: "All", count: found.length },
          ]}
          value={view}
          onChange={(value) => {
            setView(value);
            setLimit(PAGE);
          }}
        />
        <label className="search">
          <Search size={16} aria-hidden />
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Patient, ID or order number"
            aria-label="Search the worklist"
          />
        </label>
      </div>
      {rows.length > 0 ? (
        <table className="orders">
          <thead>
            <tr>
              <th className="w-priority">Priority</th>
              <th>Patient</th>
              <th>Procedure</th>
              <th className="w-check">To check</th>
              <th className="w-modality">Modality</th>
              <th className="w-time">Scan time</th>
              {manyHospitals && <th className="w-hospital">Hospital</th>}
              <th className="w-status">Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((order) => <Row key={order.id} order={order} showHospital={manyHospitals} />)}
          </tbody>
        </table>
      ) : search ? (
        <Empty title={`Nothing matches "${search}" here`}>
          {found.length > 0 ? (
            <button className="button" onClick={() => setView("All")}>Show {found.length} in other lists</button>
          ) : (
            <button className="button" onClick={() => setSearch("")}>Clear search</button>
          )}
        </Empty>
      ) : (
        <Empty title={view === "Scheduled" ? "Nothing left to report" : `No ${view.toLowerCase()} orders`} />
      )}
      {rows.length > limit && (
        <button className="button" onClick={() => setLimit(limit + PAGE)}>Show more</button>
      )}
      {selected && (
        <OrderDrawer
          key={selected.id}
          order={selected}
          waiting={orders.filter((order) =>
            order.status === "Scheduled" && order.hospital === selected.hospital && order.localCode === selected.localCode,
          ).length}
          refresh={props.refresh}
        />
      )}
    </>
  );
}

function Row({ order, showHospital }: { order: Order; showHospital: boolean }) {
  const link = `#/worklist/${order.id}`;
  return (
    <tr className={order.status === "Scheduled" ? undefined : "done"} onClick={() => (location.hash = link)}>
      <td data-cell="priority"><Priority order={order} /></td>
      <td data-cell="patient">
        <a href={link}>{order.patient.name || "Name not given"}</a>
        <small>{order.patient.mrn}</small>
      </td>
      <td data-cell="procedure">
        {order.procedure ?? <span className="muted">Order not received</span>}
        <small>{order.number}</small>
      </td>
      <td data-cell="check">
        {order.otherPerson && <PatientBadge />}
        {order.duplicates.length > 0 && <DuplicateBadge />}
        {order.repeats.length > 0 && <RepeatBadge />}
        {order.needsMapping && <MappingBadge />}
      </td>
      <td data-cell="modality">{order.modality ?? <span className="muted">–</span>}</td>
      <td data-cell="time">{order.scheduledAt ? dateTime(order.scheduledAt) : <span className="muted">–</span>}</td>
      {showHospital && <td data-cell="hospital">{order.hospital}</td>}
      <td data-cell="status"><OrderStatus status={order.status} /></td>
    </tr>
  );
}

function OrderDrawer({ order, waiting, refresh }: { order: Order; waiting: number; refresh: () => void }) {
  const { patient } = order;
  const years = age(patient.birthDate);
  const [undone, setUndone] = useState<Undone | null>(null);
  return (
    <Drawer title={patient.name || patient.mrn} onClose={() => (location.hash = "#/worklist")}>
      <Facts
        items={[
          ["Patient ID", patient.mrn],
          ["Born", <>{birthDate(patient.birthDate)}{years && ` (${years})`}</>],
          ["Sex", sexName(patient.sex)],
          ["Phone", patient.phone || "Not given"],
        ]}
      />
      {order.otherPerson && (
        <div className="note warn">
          <PatientBadge />
          <p>
            The order says <strong>{order.otherPerson.name}, {sexName(order.otherPerson.sex).toLowerCase()}</strong>, but this
            ID belongs to {patient.name}, {sexName(patient.sex).toLowerCase()}. Check with the hospital before you report.
          </p>
        </div>
      )}
      {order.duplicates.length > 0 && <Duplicates order={order} />}
      <h3>Order {order.number}</h3>
      <Facts
        items={[
          ["Status", <OrderStatus status={order.status} />],
          ["Priority", <Priority order={order} />],
          ["Procedure", <LinkedProcedure order={order} onUndone={setUndone} refresh={refresh} />],
          ["Modality", order.modality ?? "Not known"],
          ["Scan time", order.scheduledAt ? dateTime(order.scheduledAt) : "Not given"],
          ["Hospital", order.hospital],
        ]}
      />
      {order.repeats.length > 0 && (
        <div className="note warn">
          <RepeatBadge />
          <p>{order.repeats.join(", ")}: same patient, scan and time. Check with the hospital.</p>
        </div>
      )}
      {undone && <ReportsToCheck {...undone} />}
      {order.needsMapping && order.status !== "Cancelled" && (
        <Mapping order={order} waiting={waiting} refresh={refresh} />
      )}
      <Report order={order} refresh={refresh} />
    </Drawer>
  );
}

/** Puts the records side by side, so a person can judge whether they are one patient. */
function Duplicates({ order }: { order: Order }) {
  const people = [order.patient, ...order.duplicates];
  const rows: [label: string, value: (person: Order["patient"]) => string][] = [
    ["Name", (person) => person.name],
    ["Patient ID", (person) => person.mrn],
    ["Born", (person) => birthDate(person.birthDate)],
    ["Sex", (person) => sexName(person.sex)],
    ["Phone", (person) => person.phone || "Not given"],
  ];
  return (
    <div className="note warn">
      <DuplicateBadge />
      <p>This may be one person with {people.length} patient IDs. Check with the hospital.</p>
      <div className="scroll">
        <table className="compare">
          <thead>
            <tr>
              <td />
              <th>This patient</th>
              {order.duplicates.map((person) => <th key={person.mrn}>Other record</th>)}
              <td />
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, value]) => {
              const same = people.every((person) => value(person) === value(people[0]));
              return (
                <tr key={label} className={same ? "same" : undefined}>
                  <th>{label}</th>
                  {people.map((person) => <td key={person.mrn}>{value(person)}</td>)}
                  <td>{same && <Badge tone="neutral" icon={Equal}>Same</Badge>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
