# HOST REST Client API

**Version:** 9.0  
**KiSoft Value Chain Model:** 7.18  

## Overview
The HOST REST Client API provides endpoints for article management, partner integration, order planning, ASN management, transport order processing, and route dispatching.

---

## Base Servers
- `https://{api-gateway}/host-rest-client/v9`
  - `api.cloud.knapp.com` (Default)
  - `api.cloud.knapp.at`

---

## Authentication & Security

1. **OpenId-Authentication-Flow** (OpenID Connect)
   - Discovery URL: `https://auth.cloud.knapp.com/auth/realms/kcp/.well-known/openid-configuration`
   - Scopes: `openid`, `email`, `profile`, `web-origins`

2. **OAuth2-Authentication-Flow** (OAuth2)
   - Flow: `clientCredentials` / `authorizationCode`
   - Token URL: `https://auth.cloud.knapp.com/auth/realms/kcp/protocol/openid-connect/token`
   - Authorization URL: `https://auth.cloud.knapp.com/auth/realms/kcp/protocol/openid-connect/auth`
   - Scopes: `openid`, `email`, `profile`, `web-origins`

3. **Bearer-Token-Authentication** (HTTP Bearer)

---

## Common Request Headers (CloudEvents)

All endpoints accept or require the following CloudEvents headers:

| Header | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `ce-id` | `string` | Yes | Unique UUID (v1, v6, or v7) identifying the event. |
| `ce-source` | `string` | Yes | Identifier of event producer (URI reference). |
| `ce-knappaccount` | `string` | Yes | Unique identifier of the KNAPP account. |
| `ce-knappstage` | `string` | Yes | Environment type (`PROD`, `STAGE`, `QA`, `DEV`). |
| `ce-subject` | `string` | No | Subject of the event within producer context. |
| `ce-sequence` | `string` | No | Relative order string for event sequencing. |
| `ce-time` | `string` (date-time) | No | Event occurrence timestamp. |
| `ce-type` | `string` | No | Type of event (matches `x-message/type`). |
| `ce-knappinstance` | `array[string]` | No | List of unique instance identifiers (warehouses, sites, etc.). |

---

## Endpoints

### 1. Article Management (`ARTICLE`)

#### **POST** `/article-update/ArticleUpdate`
* **Description:** Telegram describes new attribute values of a previous article and its pack units.
* **Message Type:** `com.knapp.valuechain.v9.article-update.ArticleUpdate`
* **Request Body:** [`Article`](#article)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/article-delete/ArticleDelete`
* **Description:** Telegram refers to a previously sent article and optionally its pack units.
* **Message Type:** `com.knapp.valuechain.v9.article-delete.ArticleDelete`
* **Request Body:** [`ArticleReference`](#articlereference)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/partner/PartnerUpdate`
* **Description:** Telegram contains information of a partner (supplier and/or manufacturer).
* **Message Type:** `com.knapp.valuechain.v9.partner.PartnerUpdate`
* **Request Body:** [`Partner`](#partner)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/partner/PartnerDelete`
* **Description:** Telegram refers to a previously transmitted partner information (supplier and/or manufacturer).
* **Message Type:** `com.knapp.valuechain.v9.partner.PartnerDelete`
* **Request Body:** [`PartnerReference`](#partnerreference)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

---

### 2. Customer Order Planning (`CUSTOMER-ORDER`)

#### **POST** `/customer-order-planning/CapacityRequest`
* **Description:** Telegram is a request for a list of delivery time slots and their actual capacity.
* **Request Body:** [`CapacityRequest`](#capacityrequest)
* **Responses:**
  * `200`: Success ([`CapacityRequestResponse`](#capacityrequestresponse)).
  * `400`: Technical error details (`text/plain`).

#### **POST** `/customer-order-planning/CustomerOrderPlanning`
* **Description:** Telegram is used to setup a warehouse basket for a customer.
* **Request Body:** [`CustomerOrderPlanningRequest`](#customerorderplanningrequest)
* **Responses:**
  * `200`: Success ([`CustomerOrderPlanningResponse`](#customerorderplanningresponse)).
  * `400`: Technical error details (`text/plain`).

#### **POST** `/customer-order-planning/CustomerOrderPlanningConfirm`
* **Description:** Request to convert a warehouse basket of a customer to a customer order (check-out).
* **Request Body:** [`CustomerOrderPlanningConfirm`](#customerorderplanningconfirm)
* **Responses:**
  * `200`: Success ([`CustomerOrderPlanningConfirmResponse`](#customerorderplanningconfirmresponse)).
  * `400`: Technical error details (`text/plain`).

#### **POST** `/customer-order-planning/CustomerOrderPlanningConfirm2`
* **Description:** Confirm a previously planned customer order.
* **Message Type:** `com.knapp.valuechain.v9.customer-order-planning.CustomerOrderPlanningConfirm2`
* **Request Body:** [`CustomerOrderPlanningConfirm2`](#customerorderplanningconfirm2)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/customer-order-planning/CustomerOrderPlacement`
* **Description:** Request to plan and confirm (place) a customer order.
* **Request Body:** [`CustomerOrderPlanningRequest`](#customerorderplanningrequest)
* **Responses:**
  * `200`: Success ([`CustomerOrderPlanningResponse`](#customerorderplanningresponse)).
  * `400`: Technical error details (`text/plain`).

#### **POST** `/customer-order-planning/CustomerOrderPlacement2`
* **Description:** Defines a customer order with/without time slot which is processed according to its business case.
* **Message Type:** `com.knapp.valuechain.v9.customer-order-planning.CustomerOrderPlacement2`
* **Request Body:** [`CustomerOrderPlacement2Request`](#customerorderplacement2request)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/customer-order-planning/CustomerOrderGranted`
* **Description:** Refers to a previously sent and confirmed customer order granted by HOST for further processing.
* **Message Type:** `com.knapp.valuechain.v9.customer-order-planning.CustomerOrderGranted`
* **Request Body:** [`CustomerOrderGranted`](#customerordergranted)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/customer-order-planning/RenewReservation`
* **Description:** Request to renew a previously created reservation.
* **Request Body:** [`RenewReservationRequest`](#renewreservationrequest)
* **Responses:**
  * `200`: Success ([`RenewReservationResponse`](#renewreservationresponse)).
  * `400`: Technical error details (`text/plain`).

#### **POST** `/customer-order-planning/ReservationAbort`
* **Description:** Request to abort a previously created reservation.
* **Request Body:** [`ReservationAbortRequest`](#reservationabortrequest)
* **Responses:**
  * `200`: Success ([`ReservationAbortResponse`](#reservationabortresponse)).
  * `400`: Technical error details (`text/plain`).

#### **POST** `/customer-order-planning/ReservationAbort2`
* **Description:** Telegram refers to a previously created reservation to be aborted.
* **Message Type:** `com.knapp.valuechain.v9.customer-order-planning.ReservationAbort2`
* **Request Body:** [`ReservationAbort2Request`](#reservationabort2request)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/order-planning/CompanyTransferOrderCreate`
* **Description:** Company transfer order to move goods from one warehouse to another.
* **Message Type:** `com.knapp.valuechain.v9.order-planning.CompanyTransferOrderCreate`
* **Request Body:** [`CompanyTransferOrderCreate`](#companytransferordercreate)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/order-planning/SupplierReturnsOrderCreate`
* **Description:** Supplier returns order to return goods from warehouse to original supplier.
* **Message Type:** `com.knapp.valuechain.v9.order-planning.SupplierReturnsOrderCreate`
* **Request Body:** [`SupplierReturnsOrderCreate`](#supplierreturnsordercreate)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

---

### 3. Customer Returns Order Planning

#### **POST** `/customer-returns-order-planning/CustomerReturnsOrderPlacement`
* **Description:** Request to plan and confirm (place) a customer returns order.
* **Request Body:** [`CustomerReturnsOrderPlacement`](#customerreturnsorderplacement)
* **Responses:**
  * `200`: Success ([`CustomerReturnsOrderPlacementResponse`](#customerreturnsorderplacementresponse)).
  * `400`: Technical error details (`text/plain`).

---

### 4. Advanced Shipping Notice (ASN) Planning (`ASN`)

#### **POST** `/asn-planning/AsnCreate`
* **Description:** Defines an ASN with its lines describing a delivery of a supplier.
* **Message Type:** `com.knapp.valuechain.v9.asn-planning.AsnCreate`
* **Request Body:** [`AsnCreate`](#asncreate)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/asn-planning/AsnClose`
* **Description:** Telegram refers to a previously transferred ASN to close it.
* **Message Type:** `com.knapp.valuechain.v9.asn-planning.AsnClose`
* **Request Body:** [`AsnClose`](#asnclose)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

---

### 5. Transport Order Planning (`TRANSPORT-ORDER`)

#### **POST** `/transport-order-planning/TransportOrderCreate`
* **Description:** Defines a transport order with time slot.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderCreate`
* **Request Body:** [`TransportOrderCreate`](#transportordercreate)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/ReturnsTransportOrderCreate`
* **Description:** Transport order needed to process a customer returns order.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.ReturnsTransportOrderCreate`
* **Request Body:** [`ReturnsTransportOrderCreate`](#returnstransportordercreate)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/TransportOrderAbort`
* **Description:** Request to abort a transport order.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderAbort`
* **Request Body:** [`TransportOrderChange`](#transportorderchange)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/TransportOrderChangeLoadUnits`
* **Description:** Describes a change of load units of a transport order.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderChangeLoadUnits`
* **Request Body:** [`TransportOrderChangeLoadUnits`](#transportorderchangeloadunits)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/TransportOrderChangeRecipient`
* **Description:** Describes a change of recipient of a transport order.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderChangeRecipient`
* **Request Body:** [`TransportOrderChangeRecipient`](#transportorderchangerecipient)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/TransportOrderChangeTimeSlot`
* **Description:** Describes a change of time slot of a transport order.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderChangeTimeSlot`
* **Request Body:** [`TransportOrderChangeTimeSlot`](#transportorderchangetimeslot)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/TransportOrderLoadUnitsAdd`
* **Description:** Adds load units to a transport order.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderLoadUnitsAdd`
* **Request Body:** [`TransportOrderLoadUnitsAdd`](#transportorderloadunitsadd)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/TransportOrderLoadUnitsAbort`
* **Description:** Aborts specified load units of a transport order.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderLoadUnitsAbort`
* **Request Body:** [`TransportOrderLoadUnitsChange`](#transportorderloadunitschange)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/transport-order-planning/TransportOrderPicked`
* **Description:** Declares that load units of a transport order have been picked.
* **Message Type:** `com.knapp.valuechain.v9.transport-order-planning.TransportOrderPicked`
* **Request Body:** [`TransportOrderPicked`](#transportorderpicked)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/delivery-order-planning/DeliveryOrderCreate`
* **Description:** Defines article and quantities allowed to be handed over to recipient.
* **Message Type:** `com.knapp.valuechain.v9.delivery-order-planning.DeliveryOrderCreate`
* **Request Body:** [`DeliveryOrderCreate`](#deliveryordercreate)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

---

### 6. Route Dispatching (`OUTBOUND-DELIVERY-ORDER`)

#### **POST** `/route-dispatching/LoadUnitToCustomerDispatched`
* **Description:** Refers to a load unit of an outbound delivery, transport order, and route without stock info after dispatching.
* **Message Type:** `com.knapp.valuechain.v9.route-dispatching.LoadUnitToCustomerDispatched`
* **Request Body:** [`LoadUnitToCustomerDispatched`](#loadunittocustomerdispatched)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/route-dispatching/StockToCustomerDispatched`
* **Description:** Refers to a load unit of an outbound delivery, transport order, and route including stock info.
* **Message Type:** `com.knapp.valuechain.v9.route-dispatching.StockToCustomerDispatched`
* **Request Body:** [`LoadUnitStockToCustomerDispatched`](#loadunitstocktocustomerdispatched)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

#### **POST** `/route-dispatching/RouteDispatched`
* **Description:** Refers to a route and its load units ready at dispatch.
* **Message Type:** `com.knapp.valuechain.v9.route-dispatching.RouteDispatched`
* **Request Body:** [`RouteDispatched`](#routedispatched)
* **Responses:**
  * `202`: Async message accepted.
  * `400`: Invalid message format ([`ResponseBase`](#responsebase)).

---

### 7. Resource Access

#### **POST** `/resource-access/ResourceRequest`
* **Description:** Request for a list of resources (e.g. images, PDFs).
* **Message Type:** `com.knapp.valuechain.v9.resource-access.ResourceRequest`
* **Request Body:** [`ResourceRequest`](#resourcerequest)
* **Responses:**
  * `200`: Success ([`ResourceResponse`](#resourceresponse)).
  * `400`: Technical error details (`text/plain`).

---

## Component Schemas

### Core Domain Models

#### **Article**
Extends [`Customizable`](#customizable). Physical and logistical attributes of an article.
- `clientNo` (required): `Identifier`
- `articleNo` (required): `Identifier`
- `description` (required): `MediumString`
- `packUnits` (required, min 1): Array of [`PackUnit`](#packunit)
- `alternativeArticleNo`: `Identifier`
- `shortDescription`: `MediumString`
- `articleCategoryNo`: `Identifier`
- `receivingHint`: `HugeString`
- `pickMethod`: [`PickMethod`](#enums)
- `image`: [`Image`](#image)
- `minShelfLife`: `integer` (int32)
- `minShelfLifeCustomer`: `integer` (int32)
- `hazardous`: `boolean`
- `highValue`: `boolean`
- `lotTracked`: `boolean`
- `expiryDated`: `boolean`
- `originTracked`: `boolean`
- `manufacturerTracked`: `boolean`
- `conveyable`: `boolean`
- `captureSerialNumber`: `boolean`
- `inventoryFrequence`: `integer` (int32)
- `inventoryTolerance`: `integer` (int32)
- `zeroCC`: `boolean`
- `checkAll`: `boolean`
- `temperatureClassNo`: `Identifier`
- `firstPhysicalDimension`: [`PhysicalDimensionType`](#enums)
- `secondaryPhysicalDimension`: [`PhysicalDimensionType`](#enums)
- `residualTerm`: `integer` (int32)
- `durabilityTerm`: `integer` (int32)
- `solitary`: `boolean`
- `pickingHint`: `HugeString`
- `singlePiecePicking`: `boolean`
- `returnsAllowed`: `boolean`
- `empties`: `boolean`
- `mixed`: `boolean`
- `status`: [`ArticleStatus`](#enums)
- `barcodes`: Array of [`ArticleBarcode`](#articlebarcode)
- `emptiesArticles`: Array of [`EmptiesArticleReference`](#emptiesarticlereference)
- `manufacturers`: Array of [`PartnerReference`](#partnerreference)
- `mixedArticles`: Array of [`MixedArticleReference`](#mixedarticlereference)
- `attributesInstances`: Array of [`ArticleAttributesInstance`](#articleattributesinstance)

#### **PackUnit**
Extends [`Customizable`](#customizable).
- `packUnitNo` (required): `Identifier`
- `packUnitQuantity` (required): `PositiveLong`
- `dimensions`: [`Dimensions`](#dimensions)
- `origDimensions`: [`Dimensions`](#dimensions)
- `fitRatio`: `integer` (int32)
- `image`: [`Image`](#image)
- `minManipulationQuantity`: `integer` (int32)
- `packUnitExtension`: [`PackUnitExtension`](#packunitextension)
- `smallerPackUnitNo`: `Identifier`
- `stackingConstraint`: `MediumString`
- `lowerQuantityTolerance`: `integer` (int32)
- `upperQuantityTolerance`: `integer` (int32)
- `weight`: `PositiveLong`
- `origWeight`: `PositiveLong`
- `weightTolerance`: `integer` (int64)
- `status`: [`PackUnitStatus`](#enums)
- `barcodes`: Array of [`PackUnitBarcode`](#packunitbarcode)
- `attributesInstances`: Array of [`PackUnitAttributesInstance`](#packunitattributesinstance)

#### **CustomerOrder**
Extends [`Customizable`](#customizable).
- `clientNo` (required): `Identifier`
- `customerOrderNo`: `Identifier`
- `customerNo`: `Identifier`
- `businessCaseNo`: `Identifier`
- `customerOrderOptions`: [`CustomerOrderOptions`](#customerorderoptions)
- `recipientContact`: [`Contact`](#contact)
- `reservationNo`: `Identifier`
- `priority`: `integer` (int32)
- `orderLine`: Array of [`CustomerOrderLine`](#customerorderline)

#### **CustomerOrderLine**
Extends [`Customizable`](#customizable).
- `article` (required): [`ArticleReference`](#articlereference)
- `quantity` (required): [`Quantity`](#quantity)
- `customerOrderLineOptions` (required): [`CustomerOrderLineOptions`](#customerorderlineoptions)
- `customerOrderLineNo` (required): `Identifier`
- `secondaryPhysicalDimension`: [`PhysicalDimensionType`](#enums)
- `lowerQuantityTolerance`: `integer` (int32)
- `upperQuantityTolerance`: `integer` (int32)
- `lotNumber`: `MediumString`
- `originCountry`: `MediumString`
- `manufacturerNo`: `Identifier`
- `processingInformation`: `HugeString`

#### **Partner**
Extends [`Customizable`](#customizable).
- `clientNo` (required): `Identifier`
- `partnerNo` (required): `Identifier`
- `supplier` (required): `boolean`
- `manufacturer` (required): `boolean`
- `companyName` (required): `MediumString`
- `description` (required): `LargeString`
- `country`: `MediumString`
- `postalCode`: `ShortString`
- `houseNumber`: `ShortString`
- `placeName`: `MediumString`
- `street`: `MediumString`
- `phoneNumber`: `MediumString`
- `faxNumber`: `MediumString`
- `emailAddress`: `MediumString`

#### **Contact**
Extends [`Customizable`](#customizable).
- `lastName` (required): `VaultString`
- `contactNo`: `Identifier`
- `firstName`: `VaultString`
- `country`: `MediumString`
- `postalCode`: `MediumString`
- `houseNumber`: `VaultString`
- `placeName`: `VaultString`
- `street`: `VaultString`
- `addressDetails`: `VaultString`
- `instructions`: `VaultString`
- `latLng`: [`LatLng`](#latlng)
- `latLngAccess`: [`LatLng`](#latlng)
- `emailAddress`: `VaultString`
- `phoneNumber`: `VaultString`

---

### Supporting Data Structures

#### **ArticleReference**
- `clientNo` (required): `Identifier`
- `articleNo` (required): `Identifier`
- `description`: `MediumString`
- `packUnitNo`: `Identifier`

#### **CapacityRequest**
Extends [`Customizable`](#customizable).
- `clientNo` (required): `Identifier`
- `recipientAddress` (required): [`RecipientAddress`](#recipientaddress)
- `customerNo`: `Identifier`
- `from`: `string` (date-time)
- `to`: `string` (date-time)
- `maxUtilization`: `number` (double)

#### **CapacityRequestResponse**
Extends [`ResponseBase`](#responsebase).
- `clientNo` (required): `Identifier`
- `reason` (required): [`CapacityRequestReason`](#enums)
- `timeSlotCapacities`: Array of [`TimeSlotCapacity`](#timeslotcapacity)

#### **CustomerOrderPlanningRequest**
Extends [`Customizable`](#customizable).
- `customerOrder` (required): [`CustomerOrder`](#customerorder)
- `selectedTimeSlot`: [`TimeSlot`](#timeslot)
- `maxUtilization`: `number` (double)
- `autoTimeSlotSelect`: `boolean` (Default: `false`)
- `extendReservationTime`: `integer` (int32)

#### **CustomerOrderPlanningResponse**
Extends [`ResponseBase`](#responsebase).
- `clientNo` (required): `Identifier`
- `reason` (required): [`CustomerOrderPlanningReason`](#enums)
- `orderLineResponses` (required, min 1): Array of [`CustomerOrderLinePlanningResponse`](#customerorderlineplanningresponse)
- `customerOrderNo`: `Identifier`
- `reservationNo`: `Identifier`
- `alternativeTimeSlots`: Array of [`TimeSlotCapacity`](#timeslotcapacity)
- `reservationValidUntil`: `string` (date-time)

#### **CustomerReturnsOrderPlacement**
Extends [`Customizable`](#customizable).
- `clientNo` (required): `Identifier`
- `customerReturnsOrderNo` (required): `Identifier`
- `customerNo` (required): `Identifier`
- `priority` (required): `integer` (int32)
- `orderLines` (required, min 1): Array of [`CustomerReturnsOrderLineReference`](#customerreturnsorderlinereference)
- `senderContact` (required): [`Contact`](#contact)
- `selectedTimeSlot`: [`TimeSlot`](#timeslot)

#### **AsnCreate**
Extends [`Customizable`](#customizable).
- `asnNo` (required): `Identifier`
- `asnType` (required): [`AsnType`](#enums) (Default: `HOST`)
- `clientNo` (required): `Identifier`
- `siteNo` (required): `Identifier`
- `supplierNo` (required): `Identifier`
- `deliveryDate` (required): `string` (date-time)
- `asnLines` (required, min 1): Array of [`AsnCreateAsnLine`](#asncreateasnline)
- `comment`: `HugeString`

#### **TransportOrderCreate**
Extends [`Customizable`](#customizable).
- `transportOrder` (required): [`TransportOrder`](#transportorder)
- `fleetNo` (required): `Identifier`
- `outboundDeliveryNo` (required): `Identifier`
- `businessCaseNo` (required): `Identifier`
- `priority` (required): `integer` (int32)
- `receipientContact` (required): [`Contact`](#contact)
- `deliveryFrom` (required): `string` (date-time)
- `deliveryTo` (required): `string` (date-time)
- `earliestLoadingTime`: `string` (date-time)
- `latestLoadingTime`: `string` (date-time)
- `preparationDuration`: [`Duration`](#duration)
- `dispatchingDuration`: [`Duration`](#duration)
- `loadUnits`: Array of [`LoadUnitProcessed`](#loadunitprocessed)
- `changeRequestNo`: `Identifier`

#### **ResponseBase**
- `errorInformation`: `HugeString`

#### **Customizable**
- `customProperties`: Array of [`CustomProperty`](#customproperty)

#### **CustomProperty**
- `propertyKey` (required): `Identifier`
- `propertyValue` (required): `HugeString`

#### **Dimensions**
- `length` (required): `PositiveLong`
- `width` (required): `PositiveLong`
- `height` (required): `PositiveLong`

#### **LatLng**
- `latitude` (required): `number` (double)
- `longitude` (required): `number` (double)

#### **Quantity**
- `quantity` (required): `number` (double)
- `uom` (required): [`UnitOfMeasurement`](#enums)

#### **TimeSlot**
- `regionTimeSlotNo` (required): `Identifier`
- `timeSlotFrom`: `string` (date-time)
- `timeSlotTo`: `string` (date-time)

#### **TimeSlotCapacity**
- `regionTimeSlotNo` (required): `Identifier`
- `fleetNo` (required): `Identifier`
- `siteNo` (required): `Identifier`
- `timeSlotFrom` (required): `string` (date-time)
- `timeSlotTo` (required): `string` (date-time)
- `utilization`: `number` (double)
- `available` (required): `boolean`

#### **Duration**
- `days` (required): `integer` (int64)
- `hours` (required): `integer` (int64)
- `minutes` (required): `integer` (int64)
- `seconds` (required): `integer` (int64)

#### **Period**
- `startTime` (required): `string` (date-time)
- `endTime` (required): `string` (date-time)

---

### Basic Field Types

- **`Identifier`**: String (1–256 chars)
- **`ShortString`**: String (1–20 chars)
- **`MediumString`**: String (1–256 chars)
- **`LargeString`**: String (1–1024 chars)
- **`HugeString`**: String (1–4096 chars)
- **`VaultString`**: String (Used for encrypted/sensitive data)
- **`PositiveLong`**: Integer $\ge 0$ (int64)
- **`Binary`**: String (Binary payload, e.g., image)

---

### Enumerations <a name="enums"></a>

| Enum Name | Allowed Values |
| :--- | :--- |
| **`ArticleStatus`** | `INACTIVE`, `ACTIVE` |
| **`AsnLineReturnsReason`** | `OK`, `REJECTED`, `NOT_AT_HOME`, `DAMAGED` |
| **`AsnType`** | `HOST`, `RETURNS`, `MANUAL`, `UNEXPECTED` |
| **`BarcodeType`** | `UNDEFINED`, `EAN08`, `EAN13`, `C2I5` |
| **`CapacityRequestReason`** | `OK`, `ADDRESS_NOT_RESOLVABLE`, `ADDRESS_NOT_IN_REGION`, `PACKING_NOT_POSSIBLE`, `NO_REGION_AVAILABLE` |
| **`CustomerOrderLinePlanningReason`** | `OK`, `UNKNOWN_ARTICLE`, `PACKING_NOT_POSSIBLE`, `STOCK_ALLOCATION_FAILED`, `ORDER_LINE_QUANTITY_ABOVE_THRESHOLD`, `ARTICLE_CHANGE_DENIED` |
| **`CustomerOrderPlanningConfirmReason`** | `OK`, `RESERVATION_EXPIRED`, `ORDER_LINES_NOT_DEFINED`, `CUSTOMER_NO_NOT_DEFINED`, `INVALID_CUSTOMER_ORDER_NO`, `INVALID_RESERVATION_NO` |
| **`CustomerOrderPlanningReason`** | `OK`, `ADDRESS_NOT_RESOLVABLE`, `ADDRESS_NOT_IN_REGION`, `RECIPIENT_CONTACT_NOT_DEFINED`, `PRIORITY_NOT_DEFINED`, `UNKNOWN_ARTICLE`, `WINDOW_OUT_OF_PREDICTION_TIMESPAN`, `PACKING_NOT_POSSIBLE`, `UNKNOWN_CUSTOMER_ORDER_NO`, `UNKNOWN_RESERVATION_NO`, `BUSINESS_CASE_NOT_DEFINED`, `BUSINESS_CASE_NOT_SUPPORTED`, `CUSTOMER_NO_NOT_DEFINED`, `MISSING_STOCK`, `ALTERNATIVE_TIMESLOTS`, `NOT_PROVIDABLE`, `NOT_DELIVERABLE`, `NOT_WITHIN_WISH`, `CHANGE_DENIED`, `ORDER_LINES_NOT_DEFINED`, `INVALID_CUSTOMER_ORDER_NO`, `INVALID_RESERVATION_NO`, `CUSTOMER_ORDER_NO_ALREADY_EXISTS`, `NO_REGION_AVAILABLE`, `DUPLICATE_CUSTOMER_ORDER_LINE_NO`, `UNKNOWN_TIMESLOT`, `ORDER_LINE_QUANTITY_ABOVE_THRESHOLD`, `RESERVATION_EXPIRED`, `MANUAL_INTERVENTION_REQUIRED` |
| **`ExpiryDateAllocationType`** | `DURABLE`, `IGNORE_CSL`, `IGNORE_BBD`, `EXPIRED` |
| **`ImageIdentifierType`** | `URL`, `ID` |
| **`OrientationOnLoadCarrier`** | `NONE`, `LENGTH_LEFT`, `WIDTH_LEFT`, `INVERTED` |
| **`PackUnitLoadingHint`** | `ANY`, `BOTTOM_PREFERRED`, `TOP_PREFERRED` |
| **`PackUnitStatus`** | `INACTIVE`, `ACTIVE` |
| **`PackUnitStrength`** | `HARD`, `SOFT` |
| **`PhysicalDimensionType`** | `PIECES`, `WEIGHT`, `VOLUME`, `LENGTH` |
| **`PickMethod`** | `FIFO`, `LIFO`, `FEFO`, `ANY` |
| **`RenewReservationReason`** | `OK`, `RESERVATION_EXPIRED`, `TOO_LATE`, `INVALID_RESERVATION_NO` |
| **`ReservationAbortReason`** | `OK`, `INVALID_RESERVATION_NO` |
| **`ResourceType`** | `SIGNATURE_FOR_DELIVERY`, `SIGNATURE_FOR_ACCEPTANCE`, `PROOF_OF_DELIVERY`, `PROOF_OF_ACCEPTANCE`, `INCIDENT_NOT_AT_HOME`, `INCIDENT_ACCIDENT_BY_DRIVER`, `INCIDENT_ACCIDENT_BY_THIRD_PARTY`, `INCIDENT_VEHICLE_DEFECT`, `INCIDENT_TRAFFIC_JAM`, `INCIDENT_TOO_LATE`, `INCIDENT_DOCUMENTATION`, `INCIDENT_LOAD_UNIT_PROBLEM` |
| **`ReturnsOrderPlacementReason`** | `OK`, `CUSTOMER_ORDER_UNKNOWN`, `CUSTOMER_UNKNOWN`, `ADDRESS_NOT_RESOLVABLE`, `ADDRESS_NOT_IN_REGION`, `NOT_WITHIN_WISH`, `ALTERNATIVE_TIMESLOTS` |
| **`StockStatus`** | `AVAILABLE`, `LOCKED` |
| **`SurfaceElasticity`** | `PLASTIC`, `ELASTIC` |
| **`SurfaceMaterial`** | `PLASTIC`, `CARTON_ROUGH`, `CARTON_SMOOTH` |
| **`SurfaceNature`** | `EVEN`, `UNEVEN` |
| **`SurfaceType`** | `FULL`, `LENGTH_BARS`, `WIDTH_BARS`, `HEIGHT_BARS`, `PERIMETER`, `CORNERS`, `TAPERED`, `WIDTH_DISPLAY`, `HEIGHT_DISPLAY` |
| **`UnitOfMeasurement`** | `PCS`, `PIECES`, `PACKUNITS`, `G`, `KG`, `OZ`, `LB`, `MM`, `M`, `IN`, `FT`, `YD`, `MM3`, `ML`, `L`, `FLOZ`, `PT`, `GAL`, `MG` |